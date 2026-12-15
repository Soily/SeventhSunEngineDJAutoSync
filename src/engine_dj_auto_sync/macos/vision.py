"""Vision recognition of a visible, unique Engine DJ playlist."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unicodedata
from difflib import SequenceMatcher


class SidebarFrameChanged(ValueError):
    """The same window rendered a different frame before a navigation click."""


def label_key(text):
    # Vision sometimes includes the disclosure triangle as a standalone bullet.
    parts = text.strip().casefold().split(maxsplit=1)
    if len(parts) == 2 and parts[0] in ('•', '▸', '▾', '▶', '▼', '⌄', '›'):
        return parts[1]
    return text.strip().casefold()


def locate(rows, title, region):
    x, y, width, height = region
    hits = [r for r in rows if label_key(r['text']) == label_key(title)]
    if len(hits) != 1 or hits[0]['confidence'] < .9:
        raise ValueError(f'Expand Collection and keep "{title}" visible and unique in Engine DJ.')
    row = hits[0]
    if not any(label_key(r['text']) in ('collection', 'v collection') and r['y'] < row['y'] for r in rows):
        raise ValueError('Collection heading not visible above the playlist.')
    return round(x + row['x'] * width), round(y + row['y'] * height)



def sidebar_key(text):
    value = label_key(text)
    return 'collection' if value == 'v collection' else value


def compact_caption(text):
    """OCR may omit spaces next to punctuation and the truncation marker."""
    return ''.join(unicodedata.normalize('NFC', sidebar_key(text)).split())


def probe_playlist_rows(read, verify, click, region, rows, view, candidates, name, confirm, guard):
    """Select visible candidates without changing the library; confirm the full
    selected title independently. Never reuse coordinates after a UI change.
    """
    attempted = []
    # The initial visible rows bound the search. No repeated blind clicks.
    budget = len(candidates(rows))
    for _ in range(budget):
        available = [r for r in candidates(rows)
                     if not any(abs(r['point'][1] - y) <= 5 for y in attempted)]
        if not available:
            break
        def rank(row):
            # Similarity only orders non-destructive probes, never authorizes
            # an operation. Unrecognized or low-confidence text can still work.
            return SequenceMatcher(None, compact_caption(row['text']), compact_caption(name)).ratio()
        row = max(available, key=rank)
        point = row['point']
        guard()
        verify(view)
        click(point)
        attempted.append(point[1])
        time.sleep(.25)
        guard()
        confirmed = confirm()
        rows, view = read(region)
        if confirmed:
            # A selected row can change color and OCR geometry. Reacquire its
            # current position rather than using the previous frame checksum.
            current = [r for r in candidates(rows) if abs(r['point'][1] - point[1]) <= 5]
            if len(current) != 1:
                raise ValueError(f'Confirmed playlist {name!r} moved during selection.')
            guard()
            verify(view)
            return current[0], view
    return None


def _ordered(rows):
    return sorted(rows, key=lambda row: row['point'][1])


def _same_row(a, b, region):
    return (sidebar_key(a['text']) == sidebar_key(b['text'])
            and abs(_left(a, region) - _left(b, region)) <= 4)


def _left(row, region):
    return row['point'][0] - row.get('width', 0) * region[2] / 2


def _same_page(before, after, region):
    return len(before) == len(after) and all(
        _same_row(a, b, region) and abs(a['point'][1]-b['point'][1]) <= 4
        for a,b in zip(_ordered(before), _ordered(after)))


def _overlap(before, after, region, direction):
    # Match unique captions and indentation, then require a common translation.
    pairs = []
    for old in before:
        hits = [r for r in after if _same_row(old,r,region)]
        if len(hits) == 1 and sum(_same_row(old,r,region) for r in before) == 1:
            delta = direction * (hits[0]['point'][1] - old['point'][1])
            if delta > 4:
                pairs.append((old,hits[0],delta))
    if len(pairs) < 2 or max(p[2] for p in pairs)-min(p[2] for p in pairs) > 6:
        return None
    pairs.sort(key=lambda p:p[0]['point'][1])
    if any(a[1]['point'][1] >= b[1]['point'][1] for a,b in zip(pairs,pairs[1:])):
        return None
    return pairs


class ScrollPages:
    """Measure wheel displacement; keep adjacent viewports overlapping."""
    def __init__(self, read, verify, scroll, region, guard):
        self.read, self.verify, self.scroll = read, verify, scroll
        self.region, self.guard = region, guard
        self.notches = 1
        self.maximum = None  # Limited by the measured overlapping viewport.

    def step(self, rows, view, direction):
        if not rows:
            raise ValueError('No readable playlist rows for scrolling.')
        self.guard()
        self.verify(view)
        point = _ordered(rows)[len(rows)//2]['point']
        used = self.notches
        self.scroll(point, direction*used)
        time.sleep(.25)
        after, next_view = self.read(self.region)
        if _same_page(rows, after, self.region):
            time.sleep(.3)
            after, next_view = self.read(self.region)
            if _same_page(rows, after, self.region):
                self.guard()
                self.verify(next_view)
                self.scroll(point, direction)
                time.sleep(.3)
                after, next_view = self.read(self.region)
                used = 1
        if _same_page(rows,after,self.region):
            self.notches = 1
            return after,next_view,None,True
        overlap = _overlap(rows,after,self.region,direction)
        if overlap is None and used > 1:
            # Undo a potentially oversized jump using smaller steps, rather
            # than guessing that an unrelated viewport is still in the branch.
            self.maximum = self.notches = 1
            for _ in range(used):
                self.guard()
                self.verify(next_view)
                if not after:
                    break
                self.scroll(_ordered(after)[len(after)//2]['point'], -direction)
                time.sleep(.25)
                after,next_view = self.read(self.region)
                overlap = _overlap(rows,after,self.region,direction)
                if overlap is not None:
                    return after,next_view,overlap,False
                if _same_page(rows,after,self.region):
                    return self.step(after,next_view,direction)
        self.notches = 1
        if overlap and len(rows) >= 6:
            ordered = _ordered(rows)
            span = ordered[-1]['point'][1]-ordered[0]['point'][1]
            pitch = span/(len(rows)-1)
            distance = span-max(4*pitch,span*.25)
            self.notches = max(1,min(self.maximum or len(rows),int(distance*used/overlap[0][2])))
        return after,next_view,overlap,False


def _scroll_child(read, verify, click, scroll, region, rows, view, parent, child, guard):
    """Search an already expanded branch, without toggling or leaving it."""
    pages = ScrollPages(read,verify,scroll,region,guard)
    edge = _left(parent,region)
    last_y = parent['point'][1]
    seen = set()
    while True:
        for row in _ordered(rows):
            if row['point'][1] <= last_y:
                continue
            if _left(row,region) <= edge+4:
                raise ValueError(f'End of parent subtree before {child["name"]}.')
            if sidebar_key(row['text']) == sidebar_key(child['name']) and row['confidence'] >= .9:
                hits = [r for r in rows if sidebar_key(r['text']) == sidebar_key(child['name'])]
                if len(hits) != 1 or not child['unique']:
                    raise ValueError(f'Ambiguous visible playlist: {child["name"]}')
                guard()
                verify(view)
                return row,rows,view
        # All rows after the anchor belong to the branch until an outdent.
        inside = [r for r in rows if r['point'][1] >= last_y]
        if not inside:
            raise ValueError('No readable rows in expanded playlist branch.')
        signature = tuple((sidebar_key(r['text']),round(_left(r,region)),r['point'][1]) for r in _ordered(rows))
        if signature in seen:
            raise ValueError(f'Playlist scroll stopped progressing toward {child["name"]}.')
        seen.add(signature)
        rows,view,overlap,stopped = pages.step(rows,view,-1)
        if stopped:
            raise ValueError(f'Playlist not visible in expanded branch: {child["name"]}')
        # Only overlap from within the traversed branch can carry its scope.
        scoped = [p for p in overlap or () if p[0] in inside]
        if not scoped:
            raise ValueError(f'Cannot establish continuous playlist scrolling toward {child["name"]}.')
        last_y = scoped[-1][1]['point'][1]


def expand_to(read, verify, click, region, navigation, *, confirm_selection=None, guard=lambda: None, scroll=None, image=None, resize=None):
    owner=getattr(read, "__self__", None)
    if image is None:
        image = getattr(owner, "navigation_image", None)
    if resize is None:
        resize=getattr(owner,"resize_navigation",None)
    if navigation and navigation[-1].get('catalog') and image is not None and scroll is not None:
        from .navigation_adapter import navigate
        return navigate(read,verify,click,scroll,region,navigation,guard,image,confirm_selection,resize)
    # A hover/selection repaint is not a permanent navigation failure. Start
    # recognition again, never click using coordinates from a rejected frame.
    for attempt in range(3):
        try:
            return _expand_to(read, verify, click, region, navigation,
                              confirm_selection=confirm_selection, guard=guard, scroll=scroll)
        except SidebarFrameChanged:
            if attempt == 2:
                raise
            guard()


def _expand_to(read, verify, click, region, navigation, *, confirm_selection, guard, scroll):
    """Reveal a verified, unique destination; optionally probe playlist rows.

    Use fresh OCR coordinates for each disclosure click. Only known ancestors
    may be expanded; never repeatedly toggle an unverified or open branch.
    The caller still verifies the DB navigation and the final captured frame.
    """
    if not navigation:
        raise ValueError('Missing playlist navigation.')
    leaf = navigation[-1]
    if not leaf['unique'] or sidebar_key(leaf['name']) in ('collection', 'stems', 'engine library'):
        raise ValueError('Ambiguous destination playlist.')
    root = dict(name='Collection', unique=True, children=['Stems', navigation[0]['name']])
    chain = [root, *navigation]
    rows, view = read(region)
    expanded = set()
    anchor = None

    def find(node):
        if not node['unique']:
            return None
        hits = [r for r in rows if sidebar_key(r['text']) == sidebar_key(node['name'])]
        if len(hits) > 1 or (hits and hits[0]['confidence'] < .9):
            if node is leaf and confirm_selection is not None:
                return None
            raise ValueError(f'Ambiguous visible playlist: {node["name"]}')
        return hits[0] if hits else None

    def left(row):
        if 'width' not in row or not 0 < row['width'] <= 1:
            raise ValueError('Missing playlist disclosure geometry.')
        return row['point'][0] - row['width'] * region[2] / 2

    def branch_rows(parent, frame):
        edge = left(parent)
        below = sorted((r for r in frame if r['point'][1] > parent['point'][1]),
                       key=lambda r: r['point'][1])
        for row in below:
            if not 0 < row.get('width', 0) <= 1:
                continue
            if left(row) <= edge + 4:
                break
            yield row

    for _ in chain:
        collection = find(root)
        if collection is None and anchor is None and scroll is not None:
            # A previous operation may have left the tree scrolled far down.
            pages = ScrollPages(read,verify,scroll,region,guard)
            seen = set()
            while collection is None:
                signature = tuple((sidebar_key(r['text']),r['point']) for r in _ordered(rows))
                if signature in seen:
                    break
                seen.add(signature)
                rows,view,_,stopped = pages.step(rows,view,1)
                collection = find(root)
                if stopped:
                    break
        if collection is None and anchor is None:
            raise ValueError('Collection heading not visible.')
        floor = collection or anchor
        target = find(leaf)
        if target is not None:
            if target['point'][1] < floor['point'][1] or (collection is not None and target['point'][1] == floor['point'][1]):
                raise ValueError('Destination not visible under Collection.')
            guard()
            verify(view)
            return target, view
        # A clipped or misread caption is not a missing playlist. The parent
        # and database children establish the search scope. For native edits
        # use the independently verified active playlist rather than requiring
        # perfect OCR on the abbreviated sidebar text.
        if confirm_selection is not None:
            parent_node = chain[-2]
            parent = find(parent_node)
            if parent is not None and parent['point'][1] >= floor['point'][1]:
                def visible_children(frame):
                    parents = [r for r in frame if sidebar_key(r['text']) == sidebar_key(parent_node['name'])
                               and r['confidence'] >= .9]
                    if len(parents) != 1:
                        raise ValueError('Playlist parent changed during selection.')
                    return [r for r in branch_rows(parents[0], frame)
                            if sidebar_key(r['text']) not in ('collection', 'stems', 'engine library')]
                if visible_children(rows):
                    selected = probe_playlist_rows(read, verify, click, region, rows, view,
                                                   visible_children, leaf['name'], confirm_selection, guard)
                    if selected is not None:
                        return selected
                    if scroll is None:
                        raise ValueError(f'Cannot confirm active playlist {leaf["name"]!r} in visible branch; '
                                         f'captions: {[r["text"] for r in visible_children(rows)]}')
                    rows,view = read(region)
                    parent = find(parent_node)
                    if parent is None:
                        raise ValueError('Playlist parent changed during selection.')
        # Start at the deepest visible globally unique ancestor. A unique
        # destination can be verified without guessing among identical names.
        for i in range(len(chain)-2, -1, -1):
            parent = find(chain[i])
            if parent is not None and parent['point'][1] >= floor['point'][1]:
                break
        else:
            raise ValueError('No verified visible playlist ancestor.')
        node, child = chain[i], chain[i+1]

        # If a known child is visible, the parent is already expanded. Do not
        # collapse it just because the desired child is outside the viewport.
        children = {sidebar_key(name) for name in node.get('children', [])}
        edge = left(parent)
        if any(sidebar_key(r['text']) in children for r in branch_rows(parent, rows)):
            if scroll is None:
                raise ValueError(f'Playlist branch {node["name"]} already open; destination not visible.')
            anchor,rows,view = _scroll_child(read,verify,click,scroll,region,rows,view,parent,child,guard)
            if child is leaf:
                return anchor,view
            continue
        if i in expanded:
            raise ValueError(f'Playlist not revealed after expanding {node["name"]}.')
        # Vision may include the triangle in its bounding box. Otherwise the
        # disclosure is just to the left of the measured caption's left edge.
        text = parent['text'].strip()
        has_glyph = text.casefold() != sidebar_key(text)
        point = (round(edge + 5 if has_glyph else edge - 12), parent['point'][1])
        x,y,w,h = region
        if not (x <= point[0] < x+w and y <= point[1] < y+h):
            raise ValueError('Disclosure outside Engine DJ sidebar.')
        guard()
        verify(view)
        click(point)
        expanded.add(i)
        time.sleep(.45)
        rows, view = read(region)
        revealed = find(child)
        if revealed is not None:
            anchor = revealed
        if revealed is not None and (revealed['point'][1] <= parent['point'][1]
                                    or left(revealed) <= edge+4):
            raise ValueError('Unexpected child playlist position after expansion.')
    raise ValueError(f'Cannot reveal playlist {leaf["name"]}.')

def window():
    result = subprocess.run(['osascript', '-e', '''
tell application "System Events" to tell process "Engine DJ"
    if not frontmost then error "Engine DJ lost focus"
    return {unix id, position of window 1, size of window 1}
end tell'''], text=True, timeout=8, capture_output=True)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or 'No diagnostic output'
        if '(-1743)' in detail:
            raise RuntimeError(f"Allow AutoSync to control System Events in macOS Automation. {detail}")
        raise RuntimeError(f"Engine DJ window query failed (exit {result.returncode}): {detail}")
    return tuple(map(int, result.stdout.split(',')))


def capture(region, raw):
    from PySide6.QtGui import QImage
    from hashlib import sha256
    subprocess.run(['screencapture', '-x', '-R' + ','.join(map(str, region)), raw],
                   check=True, timeout=10)
    image = QImage(str(raw))
    if image.isNull():
        raise ValueError('Screen capture failed. Check Screen Recording permission.')
    return sha256(image.constBits()).hexdigest()


def recognize(image):
    if getattr(sys, 'frozen', False):
        command = [Path(sys._MEIPASS) / 'autosync-vision']
    else:
        command = ['swift', Path(__file__).with_name('mac_playlist.swift')]
    return json.loads(subprocess.check_output([*command, image], timeout=60))


def check_target(pid, region, digest):
    with tempfile.TemporaryDirectory() as tmp:
        if window()[0] != pid or capture(region, Path(tmp)/'check.png') != digest:
            raise ValueError('Engine DJ sidebar changed during recognition.')


def activate_engine():
    command = (['/usr/bin/open', '-a', 'Engine DJ'] if getattr(sys, 'frozen', False)
               else ['osascript', '-e', 'tell application "Engine DJ" to activate'])
    subprocess.run(command, check=True, timeout=10)


def target(title, navigation=None, *, guard=lambda: None):
    activate_engine()
    time.sleep(.6)
    pid, x, y, width, height = window()
    if width < 600 or height < 500:
        raise ValueError('Enlarge Engine DJ first.')
    region = (x, y + 270, 265, height - 380)
    frames = {}
    def read(region):
        with tempfile.TemporaryDirectory() as tmp:
            raw, scaled = Path(tmp)/'sidebar.png', Path(tmp)/'vision.png'
            digest = capture(region, raw)
            frames.clear()
            frames[(region, digest)] = raw.read_bytes()
            subprocess.run(['sips', '-Z', str(min(4096, 4*max(region[2:]))), raw, '--out', scaled],
                           check=True, timeout=10, stdout=subprocess.DEVNULL)
            rows = recognize(scaled)
            for row in rows:
                row['point'] = (round(region[0] + row['x']*region[2]), round(region[1] + row['y']*region[3]))
            return rows, (region, digest)
    if navigation:
        from .sidebar import measure, widen
        bounds=(pid,x,y,width,height)
        region=measure(bounds,read)[0]
        from .removal import click, scroll_sidebar
        verify=lambda v: check_target(pid,*v)
        def resize(frame,wanted,guard):
            return widen(bounds,read,frame,wanted,guard,verify)
        from ..ocr_name_matcher import OCRNameMatcher, footer_matches
        matcher=OCRNameMatcher((i,n) for i,n,_ in navigation[-1]['catalog']) if navigation[-1].get('catalog') else None
        def confirm_selection():
            if matcher is None:
                return False
            guard()
            footer=(x+width//2-300,y+height-48,600,48)
            rows,view=read(footer)
            verify(view)
            return footer_matches(matcher,navigation[-1]['id'],
                                  [[r['text'] for r in rows if r.get('confidence',0)>=.9]])
        row, (region,digest) = expand_to(read, verify,
                                     lambda point: click(pid, point), region, navigation,
                                     scroll=lambda point,steps: scroll_sidebar(pid,point,steps), guard=guard,
                                     image=frames.__getitem__,resize=resize,
                                     confirm_selection=confirm_selection if matcher is not None else None)
        point = row['point']
    else:
        rows, (_, digest) = read(region)
        point = locate(rows, title, region)
    return pid, point, region, digest
