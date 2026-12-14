"""Conservative visible-row Collection and playlist removal. Engine databases stay read-only."""
from contextlib import closing
import ctypes as c
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

from ..core.library_store import LibraryStore
from ..core.engine_library import EngineLibraryReader
from ..core.config import source_databases
from ..engine_import import batch_lock
from ..core.nas_scanner import MusicScanner
from ..removal import absent, unreferenced, check_source, move_plan, search_target, validate_cleanup, validate_direct_move, replacement_intact
from .vision import SidebarFrameChanged, activate_engine, capture, expand_to, label_key, recognize, window

COMMAND = 'Remove from Collection'
PLAYLIST_COMMAND = 'Remove from Playlist'


def exact(rows, text, key=str.casefold):
    matches = [r for r in rows if key(r['text'].strip()) == key(text)]
    if len(matches) != 1 or matches[0]['confidence'] < .9:
        raise ValueError(f'Expected one visible, exact match for {text!r}.')
    return matches[0]


def menu_label_key(text):
    """Normalize an isolated OCR glyph before a menu caption, not track titles.

    Vision occasionally includes a standalone zero or O from the menu edge.
    Do not use substring or fuzzy matching: the rest must be an exact caption.
    """
    return re.sub(r'^[0o]\s+', '', text.strip().casefold(), count=1)


def track_title_scope(batch, playlist_id=None):
    """Snapshot all captions in the selected view, including unmanaged tracks.

    A visible abbreviation is useful only against a complete, verified scope.
    Read the actual database captions (including pathless rows), not inventory
    filenames. A playlist may also display tracks from its descendants.
    """
    members = None
    if playlist_id is not None:
        h = batch.hierarchy()
        if playlist_id not in h.tree:
            raise ValueError('Old playlist disappeared.')
        ids, todo = {playlist_id}, [playlist_id]
        while todo:
            for children in h.children[todo.pop()].values():
                for child in children:
                    if child not in ids:
                        ids.add(child)
                        todo.append(child)
        members = set().union(*(h.primary.memberships.get(pid, set()) for pid in ids))
        members = {(uuid.lower(), track_id) for uuid, track_id in members}
    tracks = {}
    for path in source_databases(batch.cfg.engine_databases, batch.cfg.music_folders):
        reader = EngineLibraryReader(path, batch.mapper)
        with reader.connection() as db:
            uuid = reader._read_info(db).uuid.lower()
            for record in db.execute('SELECT id, title, filename FROM Track'):
                identity = (uuid, record['id'])
                if members is not None and identity not in members:
                    continue
                if identity in tracks:
                    raise ValueError('Duplicate database identity in title scope.')
                tracks[identity] = ((record['title'] or '').strip()
                                    or (record['filename'] or '').strip())
    if members is not None and set(tracks) != members:
        raise ValueError('Incomplete playlist title scope.')
    return tuple(sorted(tracks.items()))


def extension_space(caption):
    """Model one OCR error: a space in place of the final extension dot."""
    return re.sub(r'(?<=\S)\.(?=[a-z0-9]{2,5}$)', ' ', caption, count=1)


def title_rows(rows, title, count, scope=None):
    """Accept explicit ellipses or a missing extension dot in verified DB scope.

    Duplicate instances of that same caption are allowed only if the caller
    already verified their complete identity group and exact expected count.
    """
    key = title.casefold()
    known = None if scope is None else [caption.casefold() for _, caption in scope]
    if known is not None and known.count(key) != count:
        raise ValueError('Database title count changed or ambiguous in selected view.')
    representations = {}
    if known is not None:
        for name in set(known):
            for spelling in {name, extension_space(name)}:
                representations.setdefault(spelling, set()).add(name)
    hits = []
    for row in rows:
        text = row['text'].strip()
        visible = text.casefold()
        # Vision can return either the single Unicode ellipsis or three dots.
        suffix = '…' if visible.endswith('…') else '...' if visible.endswith('...') else ''
        prefix = visible[:-len(suffix)].rstrip() if suffix else ''
        # Compare all database captions, including literal space variants.
        # Never let an exact match conceal a collision with another caption's
        # possible OCR representation. No punctuation folding elsewhere.
        if known is not None and not suffix:
            candidates = representations.get(visible, set())
            if key in candidates:
                if candidates != {key}:
                    raise ValueError('Ambiguous extension punctuation in selected view.')
                hits.append(row)
                continue
        if visible == key:
            if known is not None and prefix and {name for name in known if name.startswith(prefix)} != {key}:
                raise ValueError('Ambiguous abbreviated title in selected view.')
            hits.append(row)
            continue
        if known is None or not suffix:
            continue
        if not prefix or not key.startswith(prefix) or len(prefix) >= len(key):
            continue
        if {name for name in known if name.startswith(prefix)} != {key}:
            raise ValueError('Ambiguous abbreviated title in selected view.')
        hits.append(row)
    if len(hits) != count or any(r['confidence'] < .9 for r in hits):
        raise ValueError(f'Expected {count} verified visible title row(s) for {title!r}. '
                         f'Visible titles: {[r["text"] for r in rows]}')
    return hits


def ensure_identity(batch, row, probe=False):
    h = batch.hierarchy()
    identity = (row['database_uuid'], row['track_id'])
    matches = h.index.get(batch.mapper.comparison_key(row['path']), [])
    if (h.root != row['root_id'] or h.primary.uuid != (row['primary_uuid'] or identity[0])
            or identity not in h.primary.members or len(matches) != 1
            or matches[0].identity != identity or matches[0].size != row['size']):
        raise ValueError('Track identity or membership changed.')
    # The DB identity and full path above authorize removal. A caption is
    # only a UI locator, not a global metadata search query.
    title = dict(track_title_scope(batch)).get(identity, '')
    if not title or not title.isprintable():
        raise ValueError('Track has no usable display caption.')
    if not probe:
        reason = check_source(batch, row)
        if reason or not batch.cfg.remove_missing or not batch.can_submit():
            raise ValueError(reason or 'Automatic removal paused or desktop in use.')
    return title


def deletion_playlist(batch, row):
    """Prefer the actual source playlist over a global Collection lookup."""
    h = batch.hierarchy()
    root = row['source_root']
    if root not in h.base:
        raise ValueError('Source no longer configured.')
    paths = batch.mapper.paths
    parent = paths.dirname(batch.mapper.comparison_key(row['path']))
    rel = paths.relpath(parent, root)
    dest = list(h.base[root]) + ([] if rel == '.' else rel.split(paths.sep))
    pid = h.resolve(dest)
    identity = (row['database_uuid'], row['track_id'])
    if pid is not None and pid != h.root and identity in h.primary.memberships.get(pid, set()):
        return pid, h.navigation(dest)
    return None, None


def click(pid, point, right=False):
    _pointer_input(pid, point, right=right)


def scroll_sidebar(pid, point, steps):
    """Tagged wheel input at a verified Engine DJ point (positive = up)."""
    _pointer_input(pid, point, steps=steps)


def _pointer_input(pid, point, right=False, steps=0):
    from .drag import Point
    from .native_input import private_source, post_event
    api = c.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
    ptr = c.c_void_p
    def function(name, result, *args):
        f = getattr(api, name)
        f.restype, f.argtypes = result, args
        return f
    release = function('CFRelease', None, ptr)
    system = function('AXUIElementCreateSystemWide', ptr)()
    element, owner = ptr(), c.c_int()
    try:
        hit = function('AXUIElementCopyElementAtPosition', c.c_int, ptr, c.c_float, c.c_float, c.POINTER(ptr))
        get_pid = function('AXUIElementGetPid', c.c_int, ptr, c.POINTER(c.c_int))
        if (hit(system, *point, c.byref(element)) or not element
                or get_pid(element, c.byref(owner)) or owner.value != pid):
            raise ValueError('Engine DJ target obscured.')
        create = function('CGEventCreateMouseEvent', ptr, ptr, c.c_int, Point, c.c_int)
        # Keep synthetic removal input separate from hardware input.
        with private_source(api) as source:
            if steps:
                # Move the pointer without clicking, then deliver a line-unit
                # wheel event at the same location. Keep both events tagged.
                post_event(api, create(source, 5, Point(*point), 0))
                create_scroll = function('CGEventCreateScrollWheelEvent', ptr,
                                         ptr, c.c_uint32, c.c_uint32, c.c_int32)
                set_location = function('CGEventSetLocation', None, ptr, Point)
                event = create_scroll(source, 1, 1, steps)
                if not event:
                    raise RuntimeError('Cannot create scroll event.')
                set_location(event, Point(*point))
                post_event(api, event)
                return
            for kind in ((5, 3, 4) if right else (1, 2)):
                event = create(
                    source, kind, Point(*point),
                    int(right and kind != 5)
                )
                post_event(api, event)
                time.sleep(.045)
    finally:
        if element:
            release(element)
        release(system)


def drag_sidebar(pid, start, end, *, guard=lambda:None):
    """Tagged Quartz drag, restricted to an already verified divider."""
    from .drag import Point
    from .native_input import private_source, post_event, bind
    api=c.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
    ptr=c.c_void_p
    release=bind(api,'CFRelease',None,ptr)
    system=bind(api,'AXUIElementCreateSystemWide',ptr)()
    hit=bind(api,'AXUIElementCopyElementAtPosition',c.c_int,ptr,c.c_float,c.c_float,c.POINTER(ptr))
    get_pid=bind(api,'AXUIElementGetPid',c.c_int,ptr,c.POINTER(c.c_int))
    try:
        for point in (start,end):
            element,owner=ptr(),c.c_int()
            try:
                if hit(system,*point,c.byref(element)) or not element or get_pid(element,c.byref(owner)) or owner.value!=pid:
                    raise ValueError('Engine DJ sidebar divider obscured.')
            finally:
                if element: release(element)
        create=bind(api,'CGEventCreateMouseEvent',ptr,ptr,c.c_int,Point,c.c_int)
        buttons=bind(api,'CGEventSourceButtonState',c.c_bool,c.c_int32,c.c_uint32)
        if buttons(1,0) or buttons(1,1):
            raise ValueError('User mouse input detected before sidebar resize.')
        with private_source(api) as source:
            def send(kind,point):
                post_event(api,create(source,kind,Point(*point),0))
            send(5,start); time.sleep(.06)
            guard()
            if window()[0]!=pid or buttons(1,0) or buttons(1,1):
                raise ValueError('Engine DJ lost focus or user input detected before sidebar resize.')
            position=start
            send(1,start)
            try:
                for step in range(1,9):
                    position=(round(start[0]+(end[0]-start[0])*step/8),start[1])
                    send(6,position); time.sleep(.025)
            finally:
                send(2,position)
    finally:
        release(system)


def check_selection(image, height, target_y):
    """Check the visible blue selection band in the left margin of Title."""
    scale = image.height()/height
    if not scale or not image.width():
        raise ValueError('Selection capture unavailable.')
    blue = []
    for j in range(image.height()):
        count = 0
        for i in range(image.width()):
            r,g,b,_ = image.pixelColor(i,j).getRgb()
            # Opening the context menu dims the selected row to about (40,47,73).
            count += b >= 64 and b-r >= 24 and b-g >= 16
        if count*2 > image.width():
            blue.append(j/scale)
    if (len(blue) < 10*scale or min(blue) >= target_y or max(blue) <= target_y
            or max(abs(y-target_y) for y in blue) > 22):
        raise ValueError('Expected only the target row selected. Clear other selections.')


def changed_popup_bounds(image, before, region, *, sidebar_anchor=None):
    """Locate a new neutral popup panel regardless of its opening direction.

    Work in logical coordinates, including Retina displays. Join text gaps
    within panel rows, then require a single coherent new rectangular panel.
    """
    x, y, w, h = region
    if (image.width(), image.height()) != (before.width(), before.height()) or not w or not h:
        return region
    step = 3
    min_width = 80 if sidebar_anchor is not None else 140
    sx, sy = image.width()/w, image.height()/h
    groups = []
    for j in range(0, h, step):
        runs = []
        start = last = None
        for i in range(0, w, step):
            px, py = int(i*sx), int(j*sy)
            r, g, b, _ = image.pixelColor(px, py).getRgb()
            old = before.pixelColor(px, py).getRgb()[:3]
            panel = (35 <= min(r,g,b) and max(r,g,b) <= 125
                     and max(r,g,b)-min(r,g,b) <= 20
                     and max(abs(a-z) for a,z in zip((r,g,b),old)) >= 12)
            if panel:
                if last is None or i-last > 30:
                    if start is not None and last-start+step >= min_width:
                        runs.append((start,last+step))
                    start = i
                last = i
        if start is not None and last-start+step >= min_width:
            runs.append((start,last+step))
        for left,right in runs:
            matches = [group for group in groups if j-group[-1][0] <= 12
                       and abs(left-group[-1][1]) <= 35
                       and abs(right-group[-1][2]) <= 35]
            if len(matches) == 1:
                matches[0].append((j,left,right))
            elif not matches:
                groups.append([(j,left,right)])
    candidates = []
    for group in groups:
        top, bottom = group[0][0], group[-1][0]+step
        height = bottom-top
        if height < 75 or len(group)*step < height*.65:
            continue
        lefts = sorted(row[1] for row in group)
        rights = sorted(row[2] for row in group)
        left, right = lefts[len(lefts)//2], rights[len(rights)//2]
        if right-left < min_width:
            continue
        if sidebar_anchor is not None:
            ax, ay = sidebar_anchor
            # The sidebar menu opens at the right-click position, possibly
            # flipped near a screen edge.
            if (min(abs(ax-x-left), abs(ax-x-right)) > 12
                    or min(abs(ay-y-top), abs(ay-y-bottom)) > 12):
                continue
        # Include the menu edges and text that crosses the sampled rectangle.
        left, top = max(0,left-6), max(0,top-6)
        right, bottom = min(w,right+6), min(h,bottom+6)
        candidates.append((x+left,y+top,right-left,bottom-top))
    return candidates[0] if len(candidates) == 1 else region


def popup_bounds(image, region):
    """Locate the gray popup panel, excluding text from the underlying table."""
    x,y,w,h = region
    sx, sy = image.width()/w, image.height()/h
    def panel(i,j):
        r,g,b,_ = image.pixelColor(int(i*sx),int(j*sy)).getRgb()
        return 42 <= min(r,g,b) and max(r,g,b) <= 108 and max(r,g,b)-min(r,g,b) <= 18

    def longest(values):
        runs = []
        start = None
        for i, ok in enumerate(values + [False]):
            if ok and start is None:
                start = i
            elif not ok and start is not None:
                runs.append((start,i))
                start = None
        return max(runs, key=lambda pair: pair[1]-pair[0], default=(0,0))

    if not sx or not sy or w < 150:
        return region
    def smooth(bits):
        return [sum(bits[max(i-2,0):i+3]) >= 3 for i in range(len(bits))]

    top,end = longest(smooth([sum(panel(i,j) for i in range(3,144,3)) >= 15
                              for j in range(h)]))
    if end-top < 85:
        return region
    left,right = longest(smooth([sum(panel(i,j) for j in range(top,end,2))*5 >= end-top
                                 for i in range(w)]))
    if right-left < 145 or left > 8:
        return region
    return (x+left,y+top,right-left,end-top)


def frame_delta(before, after, width, height):
    """Return the number and bounding rectangle of differing RGBA pixels."""
    stride = width * 4
    if width <= 0 or height <= 0 or len(before) != stride * height or len(after) != len(before):
        raise ValueError('Incompatible diagnostic pixel buffers.')
    changed = 0
    left, top, right, bottom = width, height, 0, 0
    for y in range(height):
        start = y * stride
        a, b = before[start:start+stride], after[start:start+stride]
        if a == b:
            continue
        for x in range(width):
            i = x * 4
            if a[i:i+4] != b[i:i+4]:
                changed += 1
                left, top = min(left, x), min(top, y)
                right, bottom = max(right, x+1), max(bottom, y+1)
    return changed, (left, top, right-left, bottom-top) if changed else None


def describe_frame_delta(previous, current):
    """Diagnostic only: retain neither screenshot nor OCR text in the log."""
    from PySide6.QtGui import QImage
    a, b = QImage.fromData(previous), QImage(str(current))
    if a.isNull() or b.isNull():
        return 'diagnostic image unavailable'
    size_a, size_b = (a.width(), a.height()), (b.width(), b.height())
    if size_a != size_b:
        return f'capture size changed from {size_a} to {size_b}'
    a = a.convertToFormat(QImage.Format.Format_RGBA8888)
    b = b.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = size_a
    count, bounds = frame_delta(bytes(a.constBits()), bytes(b.constBits()), width, height)
    return (f'changed_pixels={count}/{width*height}, pixel_bounds={bounds}, '
            f'capture_size={size_a}')


class Screen:
    def __init__(self):
        activate_engine()
        time.sleep(.5)
        self.bounds = window()
        self.pid, self.x, self.y, self.width, self.height = self.bounds
        if self.width < 950 or self.height < 630:
            raise ValueError('Enlarge Engine DJ.')

    def recognize(self, raw, region):
        x, y, w, h = region
        scaled = raw.with_name('ocr.png')
        subprocess.run(['sips', '-Z', str(min(4096, 4*max(w, h))), raw, '--out', scaled],
                       check=True, timeout=10, stdout=subprocess.DEVNULL)
        rows = recognize(scaled)
        for row in rows:
            row['point'] = (round(x + row['x']*w), round(y + row['y']*h))
        return rows

    def remember_frame(self, view, raw):
        # Frames are held in memory only for this removal operation, so a failed
        # verification can identify the changed area without writing screenshots
        # to a persistent diagnostics directory.
        if not hasattr(self, '_frames'):
            self._frames = {}
        data = raw.read_bytes()
        self._frames[view] = data
        return data

    def read(self, region):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)/'screen.png'
            digest = capture(region, raw)
            view = (region, digest)
            self._last_frame = (view, self.remember_frame(view, raw))
            return self.recognize(raw, region), view

    def navigation_region(self):
        from .sidebar import measure
        self._sidebar_region=measure(self.bounds,self.read)[0]
        return self._sidebar_region

    def resize_navigation(self,frame,width,guard):
        from .sidebar import widen
        self._sidebar_region=widen(self.bounds,self.read,frame,width,guard,self.verify)
        return self._sidebar_region

    def navigation_image(self, view):
        return self._frames[view]

    def read_popup(self, region, previous, *, sidebar_anchor=None):
        """Wait for a stable panel and OCR that frame, never the underlying table."""
        from PySide6.QtGui import QImage
        frame = getattr(self, '_last_frame', None)
        before = QImage.fromData(frame[1]) if frame and frame[0] == previous else None
        if sidebar_anchor is not None and (before is None or before.isNull()):
            raise ValueError('Missing pre-click frame for sidebar context menu.')
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)/'popup.png'
            crop = Path(tmp)/'panel.png'
            last = None
            for attempt in range(10):
                if attempt:
                    time.sleep(.12)
                view = (region, capture(region, raw))
                if view == previous or view != last:
                    last = view
                    continue
                image = QImage(str(raw))
                bounds = (changed_popup_bounds(image, before, region, sidebar_anchor=sidebar_anchor)
                          if before is not None and not before.isNull()
                          else popup_bounds(image, region))
                if bounds == region:
                    continue
                x, y, w, h = region
                left, top, width, height = bounds
                sx, sy = image.width()/w, image.height()/h
                panel = image.copy(round((left-x)*sx), round((top-y)*sy),
                                   round(width*sx), round(height*sy))
                if not panel.save(str(crop)):
                    raise ValueError('Cannot isolate Engine DJ menu.')
                self.remember_frame(view, raw)
                return self.recognize(crop, bounds), view
        raise ValueError(f'No stable Engine DJ context menu at {region}. No command selected.')

    def close_menu(self, view):
        from .native_input import keypress
        self.verify(view)
        if window() != self.bounds:
            raise ValueError('Engine DJ window changed before menu dismissal.')
        keypress(53)  # Escape; tagged like other AutoSync input.
        time.sleep(.25)
        self.menu_active = False

    def verify_selection(self, header, point):
        from PySide6.QtGui import QImage
        left, top = header
        region = (left-18, top+17, 5, self.y+self.height-58-(top+17))
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)/'selection.png'
            capture(region, raw)
            check_selection(QImage(str(raw)), region[3], point[1]-region[1])

    def verify(self, view):
        region, digest = view
        with tempfile.TemporaryDirectory() as tmp:
            current = window()
            if current != self.bounds:
                raise ValueError(f'Engine DJ view changed: window identity or geometry; '
                                 f'expected={self.bounds}, current={current}, region={region}.')
            raw = Path(tmp)/'check.png'
            if capture(region, raw) != digest:
                previous = getattr(self, '_frames', {}).get(view)
                detail = 'original diagnostic frame unavailable'
                if previous is not None:
                    try:
                        detail = describe_frame_delta(previous, raw)
                    except Exception as exc:
                        # Diagnostics must not change the original rejection.
                        detail = f'pixel diagnostic unavailable ({type(exc).__name__})'
                raise SidebarFrameChanged(f'Engine DJ view changed: capture checksum mismatch; '
                                 f'region={region}; {detail}.')


def verified_playlist(batch, row):
    plan = row['move_target']
    h = batch.hierarchy()
    if not batch.cfg.detect_moves:
        raise ValueError('Move target verification: move detection disabled.')
    if not batch.cfg.remove_missing:
        raise ValueError('Move target verification: managed removal disabled.')
    if not batch.can_submit():
        raise ValueError('Move target verification: automatic session cannot submit (see Submission deferred).')
    if h.root != row['root_id']:
        raise ValueError('Move target verification: configured playlist root changed.')
    if h.primary.uuid.lower() != (row['primary_uuid'] or row['database_uuid']):
        raise ValueError('Move target verification: primary database identity changed.')
    current_plan = move_plan(batch, h, row)
    if current_plan != plan:
        if isinstance(current_plan, dict):
            fields = sorted(key for key in current_plan.keys() | plan.keys()
                            if current_plan.get(key) != plan.get(key) or
                            (key in current_plan) != (key in plan))
            detail = f'changed fields={fields}'
        else:
            detail = f'plan unavailable: {current_plan}'
        raise ValueError(f'Move target verification: move plan changed; {detail}.')
    node = plan['navigation'][-1]
    name = node['name']
    key = label_key(name)
    if (not node['space_unique'] or key in ('collection', 'stems', 'engine library')
            or sum(label_key(n) == key for n, _ in h.tree.values()) != 1
            or plan['filename'] != Path(row['path']).name):
        raise ValueError('Ambiguous old playlist or filename.')
    # move_plan stores only the nearest unique anchor. Recover the full DB
    # ancestor chain so a collapsed parent can be revealed after login.
    pid = plan['playlist_id']
    destination, seen = [], set()
    while pid != h.root:
        if pid in seen or pid not in h.tree:
            raise ValueError('Old playlist is outside the configured hierarchy.')
        seen.add(pid)
        caption, pid = h.tree[pid]
        destination.append(caption)
    navigation = h.navigation(tuple(reversed(destination)))
    if not navigation or navigation[-1]['id'] != plan['playlist_id']:
        raise ValueError('Old playlist navigation changed.')
    return name, navigation


def cleanup_group(batch, row):
    """Only interchangeable candidates may share a visible Collection title."""
    tracks = {}
    for path in source_databases(batch.cfg.engine_databases, batch.cfg.music_folders):
        for track in EngineLibraryReader(path, batch.mapper).tracks():
            key = (track.database_uuid.lower(), track.id)
            if key in tracks:
                raise ValueError('Duplicate database identity.')
            tracks[key] = track
    identity = (row['database_uuid'], row['track_id'])
    if identity not in tracks:
        raise ValueError('Old track unavailable.')
    def caption(track):
        return track.title.strip() or track.filename.strip()
    title = caption(tracks[identity])
    if not title or not title.isprintable():
        raise ValueError('No complete title.')
    if row.get('direct_collection'):
        validate_direct_move(batch, row)
        # The original playlist and its exact unique visible row are rechecked.
        # Titles in other playlists are irrelevant to this scoped operation.
        return title, {identity: row}, False
    normalized = ' '.join(title.casefold().split())
    with closing(sqlite3.connect(batch.inventory)) as db:
        pending = {(u, i): json.loads(data) for u, i, data in db.execute(
            'SELECT uuid,track,evidence FROM move_cleanup WHERE submitted=0')}
    pending[identity] = row
    group = {}
    live = False
    for key, track in tracks.items():
        name = caption(track)
        if ' '.join(name.casefold().split()) != normalized:
            continue
        if (key == tuple(row['replacement']) and name == title and track.available
                and track.resolved_path == row['move_to'] and track.size == row['size']):
            live = True
            continue
        item = pending.get(key)
        if (not item or name != title or item['replacement'] != row['replacement']
                or item['move_to'] != row['move_to'] or item['path'] != track.resolved_path
                or key != (item['database_uuid'], item['track_id'])):
            raise ValueError('Same title belongs to a protected or unverified track.')
        validate_cleanup(batch, item)
        group[key] = item
    return title, group, live


def submit_group(batch, group, current, screen, command, view):
    # Journal every possible ID before ONE click. Only a verified ID difference
    # releases the surviving candidates for another cycle.
    others = [key for key in group if key != current]
    with closing(sqlite3.connect(batch.inventory)) as db, db:
        for key in others:
            if db.execute('UPDATE move_cleanup SET submitted=1 WHERE uuid=? AND track=? AND submitted=0',
                          key).rowcount != 1:
                raise ValueError('Cleanup queue changed.')
        screen.verify(view)
        if not batch.can_submit():
            raise ValueError('Automatic session paused.')
    try:
        click(screen.pid, command)
        for _ in range(12):
            gone = [key for key, item in group.items()
                    if absent(batch.cfg, item) and unreferenced(batch.cfg, key)]
            if gone:
                break
            time.sleep(.25)
        if len(gone) != 1 or not replacement_intact(batch, group[gone[0]]):
            return 'unconfirmed'
        with closing(sqlite3.connect(batch.inventory)) as db, db:
            db.execute('DELETE FROM move_cleanup WHERE uuid=? AND track=?', gone[0])
            db.executemany('UPDATE move_cleanup SET submitted=0 WHERE uuid=? AND track=?',
                           [key for key in group if key != gone[0]])
        LibraryStore(batch.inventory).activity('Verified move cleanup', group[gone[0]]['path'])
        batch.log.info('Verified old Collection record absent: %s', group[gone[0]]['path'])
        return 'verified-group'
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        batch.log.warning('Group submission unconfirmed: %s', exc)
        return 'unconfirmed'


def open_menu(screen, title, probe=False, *, playlist=None, cleanup_count=0, live=False, direct=False, scope=None, navigation=None, guard=lambda: None):
    x, y, w, h = screen.x, screen.y, screen.width, screen.height
    sidebar_region = screen.navigation_region() if hasattr(screen, "navigation_region") else (x, y+270, 265, h-380)
    command_text = COMMAND
    if navigation:
        if playlist != navigation[-1]['name']:
            raise ValueError('Old playlist navigation mismatch.')
        target, view = expand_to(screen.read, screen.verify,
                                 lambda point: click(screen.pid, point), sidebar_region, navigation,
                                 scroll=lambda point,steps: scroll_sidebar(screen.pid,point,steps), guard=guard)
        direct = True
    else:
        sidebar, view = screen.read(sidebar_region)
        collection = exact(sidebar, 'Collection', lambda s: label_key(s).removeprefix('v '))
        target = collection
        if playlist is not None:
            direct = True
            target = exact(sidebar, playlist, label_key)
            if target['point'][1] <= collection['point'][1]:
                raise ValueError('Old playlist not visible under Collection.')
    screen.verify(view)
    click(screen.pid, target['point'])
    time.sleep(.5)
    verify_footer = playlist is not None or bool(cleanup_count) or scope is not None
    if verify_footer:
        footer, footer_view = screen.read((x+w//2-300, y+h-48, 600, 48))
        pattern = re.compile(re.escape(playlist or 'Collection') + r'\s*\(\s*\d+\s+Tracks?\b', re.I)
        hits = [r for r in footer if pattern.match(r['text'].strip())]
        if len(hits) != 1 or hits[0]['confidence'] < .9:
            raise ValueError('Cannot verify active view in Engine DJ footer.')
    # Restrict text matches to the Title column. Abbreviations require DB scope.
    sidebar_region=getattr(screen,"_sidebar_region",sidebar_region)
    table_left=sidebar_region[0]+sidebar_region[2]
    remaining=x+w-table_left
    region = (table_left, y+220, min(680,remaining), h-278)
    def positions(rows):
        header = exact(rows, 'Title')
        artist = exact(rows, 'Artist')
        left, top = header['point']
        right, second = artist['point']
        if abs(top-second) > 8 or right <= left:
            raise ValueError('Show Title followed by Artist in Engine DJ.')
        tracks = [r for r in rows if left-18 <= r['point'][0] < right-10 and r['point'][1] > top+14]
        if probe:
            print('Visible titles:', [r['text'] for r in tracks], flush=True)
        # A clipped row is left-aligned even when its center is far from the
        # header. When Vision supplies bounds, exclude other table columns.
        if 'width' in header and 'width' in artist:
            header_left = left - header['width'] * region[2] / 2
            artist_left = right - artist['width'] * region[2] / 2
            tracks = [r for r in tracks if 'width' in r
                      and abs(r['point'][0] - r['width'] * region[2] / 2 - header_left) <= 16
                      and r['point'][0] + r['width'] * region[2] / 2 < artist_left + 4]
        hits = title_rows(tracks, title, cleanup_count + int(live) if cleanup_count else 1, scope)
        points = sorted((r['point'] for r in hits), key=lambda p: p[1])
        if any(b[1]-a[1] < 15 for a,b in zip(points, points[1:])):
            raise ValueError('Ambiguous Collection rows.')
        return points

    rows, view = screen.read(region)
    if w-265 > region[2] and not any(r['text'].strip().casefold() == 'artist' for r in rows):
        region = (table_left, y+220, remaining, h-278)
        rows, view = screen.read(region)
    points = positions(rows)
    screen.verify(view)
    time.sleep(.15)
    for index, point in enumerate(points):
        selected, view = screen.read(region)
        checked = positions(selected)
        if len(checked) != len(points) or any(abs(a-b) > 3 for p,q in zip(points,checked)
                                              for a,b in zip(p,q)):
            raise ValueError('Track moved before context click.')
        screen.verify(view)
        if verify_footer:
            screen.verify(footer_view)
        result = inspect_row(screen, point, view, exact(selected, 'Title')['point'],
                             command_text, live, probe, direct=direct)
        if result is not None:
            return result
        if index or not live:
            break
    raise ValueError('No verified missing track menu.')


def inspect_row(screen, point, view, header, command_text, live, probe, *, direct=False):
    x,y,w,h = screen.x,screen.y,screen.width,screen.height
    # Qt can open a context menu in any direction depending on space.
    left = max(x, point[0]-360)
    right = min(x+w, point[0]+420)
    top = max(y, point[1]-420)
    bottom = min(y+h-4, point[1]+420)
    menu_region = (left, top, right-left, bottom-top)
    before, previous = screen.read(menu_region)
    if any(menu_label_key(r['text']) == command_text.casefold() for r in before):
        raise ValueError('Close the existing menu first.')
    screen.verify(view)
    screen.menu_active = True
    click(screen.pid, point, right=True)
    time.sleep(.4)
    menu, view = screen.read_popup(menu_region, previous)
    screen.menu_view = view
    if probe:
        print('Menu region:', [r['text'] for r in menu], flush=True)
    try:
        command_row = exact(menu, command_text, key=menu_label_key)
        command = command_row['point']
        repaired = command_row['text'].strip().casefold() != command_text.casefold()
        if direct:
            # Both commands appear in a playlist. Require the missing-file menu.
            unlink = exact(menu, PLAYLIST_COMMAND, key=menu_label_key)['point']
            if not 12 <= command[1]-unlink[1] <= 45 or abs(unlink[0]-command[0]) > 45:
                raise ValueError('Unexpected playlist menu layout.')
        if live or direct or repaired:
            # The replacement has the same title. Only inspect the live menu;
            # never invoke any command in it.
            labels = {menu_label_key(r['text']) for r in menu}
            if 'show in finder' in labels or 're-import track information' in labels:
                if 'relocate missing file' in labels:
                    raise ValueError('Contradictory menu.')
                if direct or (repaired and not live):
                    raise ValueError('Old track row is still available.')
                screen.close_menu(view)
                return None
            stems = exact(menu, 'Remove stems from Collection', key=menu_label_key)['point']
            missing = exact(menu, 'Relocate Missing File', key=menu_label_key)['point']
            if not (12 <= stems[1]-command[1] <= 45 and 12 <= missing[1]-stems[1] <= 45
                    and max(abs(stems[0]-command[0]), abs(missing[0]-command[0])) < 45):
                raise ValueError('Unexpected missing-track menu layout.')
    except ValueError as exc:
        labels = [(r['text'], r['confidence']) for r in menu]
        raise ValueError(f'{exc} Menu OCR: {labels}') from exc
    screen.verify_selection(header, point)
    screen.verify(view)
    return command, view


def recheck_files(batch, row):
    scan = MusicScanner(batch.cfg).scan()
    if not scan.successful or not scan.files:
        raise ValueError('Source scan incomplete or empty.')
    matches = [Path(f.path) for f in scan.files
               if (f.size, f.modified_ns) == (row['size'], row['modified_ns'])]
    if 'move_to' in row.keys():
        if matches != [Path(row['move_to'])]:
            raise ValueError('Move destination changed or ambiguous.')
    elif batch.cfg.detect_moves and matches:
        raise ValueError('Possible move or rename during removal.')
    if check_source(batch, row) or not batch.can_submit():
        raise ValueError('Source returned or automatic session paused.')


def remove(batch, row):
    submitted = False
    screen = None
    batch.removal_preflight_safe = False
    def guard():
        if not batch.can_submit():
            raise ValueError('Automatic removal paused or desktop in use.')
    try:
        with batch_lock(Path.home()/'Library'/'Caches'/'SeventhSunAutoSync-desktop.lock'):
            if 'cleanup' in row.keys() or 'direct_collection' in row.keys():
                title, group, live = cleanup_group(batch, row)
                screen = Screen()
                playlist_id = None
                if row.get('direct_collection'):
                    playlist, navigation = verified_playlist(batch, row)
                    playlist_id = row['move_target']['playlist_id']
                    scope = track_title_scope(batch, playlist_id)
                    command, view = open_menu(screen, title, playlist=playlist, direct=True, scope=scope, navigation=navigation, guard=guard)
                    if verified_playlist(batch, row) != (playlist, navigation):
                        raise ValueError('Old playlist changed.')
                else:
                    scope = track_title_scope(batch)
                    command, view = open_menu(screen, title, cleanup_count=len(group), live=live, scope=scope)
                for item in group.values():
                    recheck_files(batch, item)
                if cleanup_group(batch, row) != (title, group, live):
                    raise ValueError('Collection group changed.')
                if len(group) > 1:
                    if track_title_scope(batch, playlist_id) != scope:
                        raise ValueError('Title scope changed.')
                    current = (row['database_uuid'], row['track_id'])
                    return submit_group(batch, group, current, screen, command, view)
            elif 'move_target' in row.keys():
                raise ValueError('Move requires verified Collection removal evidence.')
            else:
                title = ensure_identity(batch, row)
                screen = Screen()
                playlist_id, navigation = deletion_playlist(batch, row)
                scope = track_title_scope(batch, playlist_id)
                if navigation:
                    command, view = open_menu(screen, title, playlist=navigation[-1]['name'],
                                              direct=True, scope=scope, navigation=navigation, guard=guard)
                else:
                    command, view = open_menu(screen, title, scope=scope)
                if ensure_identity(batch, row) != title or deletion_playlist(batch, row) != (playlist_id, navigation):
                    raise ValueError('Track identity or original playlist changed.')
                recheck_files(batch, row)
            if track_title_scope(batch, playlist_id) != scope:
                raise ValueError('Title scope changed.')
            screen.verify(view)
            if check_source(batch, row) or not batch.can_submit():
                raise ValueError('Source returned or automatic session paused.')
            submitted = True
            click(screen.pid, command)
            return 'submitted'
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        if not submitted:
            if screen is not None and getattr(screen, 'menu_active', False):
                try:
                    if getattr(screen, 'menu_view', None) is None:
                        raise ValueError('Unverified open menu.')
                    screen.close_menu(screen.menu_view)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    batch.removal_hold = str(exc)
            batch.removal_preflight_safe = not getattr(screen, 'menu_active', False)
        batch.log.warning('Mac removal: %s', exc, exc_info=True)
        return 'unconfirmed' if submitted else 'deferred: ' + str(exc)


def probe():
    import argparse
    import logging
    from ..core.config import AppConfig
    from ..sync_service import RuntimeState
    from .backend import MacHierarchyBatch
    parser = argparse.ArgumentParser(description='Inspect a managed row. Never execute a removal.')
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    cfg = AppConfig.load(Path('config.json'))
    database = Path(cfg.inventory_database)
    state = RuntimeState(database, cfg.startup_mode)
    if state.mode() != 'performance':
        parser.error('Select Performance Mode first.')
    store = LibraryStore(database)
    batch = MacHierarchyBatch(cfg, database, state.directory, logging.getLogger(), lambda: False)
    with batch_lock(state.directory/'batch.lock'), closing(store._connect()) as db:
        records = db.execute("""SELECT m.*, f.path, f.size FROM managed_tracks m
            JOIN music_files f USING(path_key) WHERE f.path=? AND f.status='ready'""",
                             (str(args.file.absolute()),)).fetchall()
        if len(records) != 1:
            parser.error('Expected one ready, AutoSync-managed track.')
        title = ensure_identity(batch, records[0], probe=True)
        print('Managed track:', title, flush=True)
        screen = Screen()
        point, view = open_menu(screen, title, probe=True, scope=track_title_scope(batch))
        screen.verify(view)
        print('Probe only. Found', COMMAND, point, '— press Escape.')


if __name__ == '__main__':
    probe()
