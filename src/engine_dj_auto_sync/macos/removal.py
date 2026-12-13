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
from ..engine_import import batch_lock
from ..core.nas_scanner import MusicScanner
from ..removal import check_source, move_plan, search_target, validate_cleanup
from .drag import Point
from .vision import capture, label_key, window

COMMAND = 'Remove from Collection'
PLAYLIST_COMMAND = 'Remove from Playlist'


def exact(rows, text, key=str.casefold):
    matches = [r for r in rows if key(r['text'].strip()) == key(text)]
    if len(matches) != 1 or matches[0]['confidence'] < .9:
        raise ValueError(f'Expected one visible, exact match for {text!r}.')
    return matches[0]


def ensure_identity(batch, row, probe=False):
    h = batch.hierarchy()
    identity = (row['database_uuid'], row['track_id'])
    matches = h.index.get(batch.mapper.comparison_key(row['path']), [])
    if (h.root != row['root_id'] or h.primary.uuid != (row['primary_uuid'] or identity[0])
            or identity not in h.primary.members or len(matches) != 1
            or matches[0].identity != identity or matches[0].size != row['size']):
        raise ValueError('Track identity or membership changed.')
    target = search_target(batch.cfg, batch.mapper, row)
    if not target or target['filename'] != Path(row['path']).name:
        raise ValueError('Track title, filename or path is ambiguous.')
    if not probe:
        reason = check_source(batch, row)
        if reason or not batch.cfg.remove_missing or not batch.can_submit():
            raise ValueError(reason or 'Automatic removal paused or desktop in use.')
    return target['title']


def click(pid, point, right=False):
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
        post = function('CGEventPost', None, c.c_int, ptr)
        flags = function('CGEventSetFlags', None, ptr, c.c_uint64)
        for kind in ((3, 4) if right else (1, 2)):
            event = create(None, kind, Point(*point), int(right))
            if not event:
                raise RuntimeError('Cannot create pointer event.')
            flags(event, 0)
            post(0, event)
            release(event)
            time.sleep(.045)
    finally:
        if element:
            release(element)
        release(system)


class Screen:
    def __init__(self):
        subprocess.run(['osascript', '-e', 'tell application "Engine DJ" to activate'],
                       check=True, timeout=10)
        time.sleep(.5)
        self.bounds = window()
        self.pid, self.x, self.y, self.width, self.height = self.bounds
        if self.width < 950 or self.height < 630:
            raise ValueError('Enlarge Engine DJ.')

    def read(self, region):
        x, y, w, h = region
        with tempfile.TemporaryDirectory() as tmp:
            raw, scaled = Path(tmp)/'screen.png', Path(tmp)/'ocr.png'
            digest = capture(region, raw)
            subprocess.run(['sips', '-Z', str(4*max(w, h)), raw, '--out', scaled],
                           check=True, timeout=10, stdout=subprocess.DEVNULL)
            rows = json.loads(subprocess.check_output(
                ['swift', Path(__file__).with_name('mac_playlist.swift'), scaled], timeout=60))
        for row in rows:
            row['point'] = (round(x + row['x']*w), round(y + row['y']*h))
        return rows, (region, digest)

    def verify(self, view):
        region, digest = view
        with tempfile.TemporaryDirectory() as tmp:
            if window() != self.bounds or capture(region, Path(tmp)/'check.png') != digest:
                raise ValueError('Engine DJ view changed.')


def verified_playlist(batch, row):
    plan = row['move_target']
    h = batch.hierarchy()
    if (not batch.cfg.detect_moves or not batch.cfg.remove_missing or not batch.can_submit()
            or h.root != row['root_id'] or h.primary.uuid.lower() != (row['primary_uuid'] or row['database_uuid'])
            or move_plan(batch, h, row) != plan):
        raise ValueError('Move target or automatic session changed.')
    node = plan['navigation'][-1]
    name = node['name']
    key = label_key(name)
    if (not node['space_unique'] or key in ('collection', 'stems', 'engine library')
            or sum(label_key(n) == key for n, _ in h.tree.values()) != 1
            or plan['filename'] != Path(row['path']).name):
        raise ValueError('Ambiguous old playlist or filename.')
    return name


def open_menu(screen, title, probe=False, *, playlist=None, cleanup_path=None):
    x, y, w, h = screen.x, screen.y, screen.width, screen.height
    sidebar, view = screen.read((x, y+270, 265, h-380))
    collection = exact(sidebar, 'Collection', lambda s: label_key(s).removeprefix('v '))
    target = collection
    command_text = COMMAND
    if playlist is not None:
        target = exact(sidebar, playlist, label_key)
        if target['point'][1] <= collection['point'][1]:
            raise ValueError('Old playlist not visible under Collection.')
        command_text = PLAYLIST_COMMAND
    screen.verify(view)
    click(screen.pid, target['point'])
    time.sleep(.5)
    if playlist is not None or cleanup_path is not None:
        footer, footer_view = screen.read((x+w//2-300, y+h-48, 600, 48))
        pattern = re.compile(re.escape(playlist or 'Collection') + r'\s*\(\s*\d+\s+Tracks?\b', re.I)
        hits = [r for r in footer if pattern.match(r['text'].strip())]
        if len(hits) != 1 or hits[0]['confidence'] < .9:
            raise ValueError('Cannot verify active view in Engine DJ footer.')
    # Restrict text matches to the Title column. A clipped title is not proof.
    region = (x+265, y+220, min(680, w-265), h-278)
    if cleanup_path and title is None:
        # A duplicate title can only be targeted by its full visible path.
        region = (x+265, y+220, w-265, h-278)
        rows, view = screen.read(region)
        headers = [r for r in rows if r['text'].strip().casefold() in
                   ('file path', 'path', 'location', 'file location') and r['point'][1] < y+270]
        if len(headers) != 1 or headers[0]['confidence'] < .9:
            raise ValueError('Show the full file path column for duplicate titles.')
        left, top = headers[0]['point']
        right = min((r['point'][0] for r in rows if abs(r['point'][1]-top) < 8
                     and r['point'][0] > left), default=x+w)
        title = cleanup_path
        point = exact(rows, title, str)['point']
        if not (left-18 <= point[0] < right-10 and point[1] > top+14):
            raise ValueError('Cannot verify full path in the path column.')
    else:
        rows, view = screen.read(region)
        header = exact(rows, 'Title')
        artist = exact(rows, 'Artist')
        left, top = header['point']
        right, second = artist['point']
        if abs(top-second) > 8 or right <= left:
            raise ValueError('Show Title followed by Artist in Engine DJ.')
        tracks = [r for r in rows if left-18 <= r['point'][0] < right-10 and r['point'][1] > top+14]
        if probe:
            print('Visible titles:', [r['text'] for r in tracks], flush=True)
        point = exact(tracks, title)['point']
    screen.verify(view)
    click(screen.pid, point)
    time.sleep(.35)
    selected, view = screen.read(region)
    selected_point = exact(selected, title, str if cleanup_path else str.casefold)['point']
    if any(abs(a-b) > 3 for a, b in zip(point, selected_point)):
        raise ValueError('Track moved after selection.')
    screen.verify(view)
    left = min(point[0]-15, x+w-400)
    menu_region = (left, y+35, 400, h-40)
    before, previous = screen.read(menu_region)
    if any(r['text'].strip().casefold() == command_text.casefold() for r in before):
        raise ValueError('Close the existing menu first.')
    screen.verify(view)
    if playlist is not None or cleanup_path is not None:
        screen.verify(footer_view)
    click(screen.pid, point, right=True)
    time.sleep(.4)
    menu, view = screen.read(menu_region)
    if probe:
        print('Menu region:', [r['text'] for r in menu], flush=True)
    command = exact(menu, command_text)['point']
    if previous == view:
        raise ValueError('No new context menu detected.')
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
    try:
        with batch_lock(Path.home()/'Library'/'Caches'/'SeventhSunAutoSync-desktop.lock'):
            if 'cleanup' in row.keys():
                validate_cleanup(batch, row)
                target = search_target(batch.cfg, batch.mapper, row)
                screen = Screen()
                command, view = open_menu(screen, target['title'] if target else None,
                                          cleanup_path=row['path'])
                recheck_files(batch, row)
                validate_cleanup(batch, row)
                if search_target(batch.cfg, batch.mapper, row) != target:
                    raise ValueError('Collection title changed.')
            elif 'move_target' in row.keys():
                playlist = verified_playlist(batch, row)
                screen = Screen()
                command, view = open_menu(screen, row['move_target']['title'], playlist=playlist)
                recheck_files(batch, row)
                if verified_playlist(batch, row) != playlist:
                    raise ValueError('Old playlist changed.')
            else:
                title = ensure_identity(batch, row)
                screen = Screen()
                command, view = open_menu(screen, title)
                if ensure_identity(batch, row) != title:
                    raise ValueError('Track title changed.')
                recheck_files(batch, row)
            screen.verify(view)
            if check_source(batch, row) or not batch.can_submit():
                raise ValueError('Source returned or automatic session paused.')
            submitted = True
            click(screen.pid, command)
            return 'submitted'
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        batch.log.warning('Mac removal: %s', exc)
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
        point, view = open_menu(screen, title, probe=True)
        screen.verify(view)
        print('Probe only. Found', COMMAND, point, '— press Escape.')


if __name__ == '__main__':
    probe()
