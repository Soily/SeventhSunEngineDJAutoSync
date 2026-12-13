"""One explicit local folder drop. Run in Terminal on the Mac desktop."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.engine_import import batch_lock
from engine_dj_auto_sync.hierarchy_import import validate_source
from engine_dj_auto_sync.local_preview import local_hierarchy


def label_key(text):
    # Vision sometimes includes the disclosure triangle as a standalone bullet.
    parts = text.strip().casefold().split(maxsplit=1)
    if len(parts) == 2 and parts[0] in ('•', '▸', '▾', '▶', '▼', '⌄', '›'):
        return parts[1]
    return text.strip().casefold()


def select(h, folder):
    name = h.cfg.target_playlist
    if sum(count for title, count in h.title_counts.items()
           if label_key(title) == label_key(name)) != 1:
        raise ValueError('Playlist name is not unique in Engine DJ.')
    actions = [a for a in h.plan()[1] if a['kind'] == 'folder' and not a['target']
               and Path(a['path']) == folder]
    if len(actions) != 1 or any(h.index.get(r['key']) for r in actions[0]['rows']):
        raise ValueError('Expected one pending folder of new tracks directly under the target.')
    return actions[0]


def locate(rows, title, region):
    x, y, width, height = region
    hits = [r for r in rows if label_key(r['text']) == label_key(title)]
    if len(hits) != 1 or hits[0]['confidence'] < .9:
        raise ValueError(f'No unique high-confidence playlist match: {rows}')
    row = hits[0]
    if not any('collection' in r['text'].casefold() and r['y'] < row['y'] for r in rows):
        raise ValueError('Collection heading not visible above the playlist.')
    return round(x + row['x'] * width), round(y + row['y'] * height)


def window():
    output = subprocess.check_output(['osascript', '-e', '''
tell application "System Events" to tell process "Engine DJ"
    if not frontmost then error "Engine DJ lost focus"
    return {unix id, position of window 1, size of window 1}
end tell'''], text=True, timeout=8)
    return tuple(map(int, output.split(',')))


def target(title):
    subprocess.run(['osascript', '-e', 'tell application "Engine DJ" to activate'], check=True)
    time.sleep(.6)
    bounds = window()
    pid, x, y, width, height = bounds
    if width < 600 or height < 500:
        raise ValueError('Enlarge Engine DJ first.')
    region = (x, y + 270, 265, height - 380)
    with tempfile.TemporaryDirectory() as tmp:
        raw, scaled = Path(tmp)/'sidebar.png', Path(tmp)/'vision.png'
        def capture():
            subprocess.run(['screencapture', '-x', '-R' + ','.join(map(str, region)), raw], check=True)
            subprocess.run(['sips', '-Z', str(4*max(region[2:])), raw, '--out', scaled],
                           check=True, stdout=subprocess.DEVNULL)
            from PySide6.QtGui import QImage
            image = QImage(str(raw))
            if image.isNull():
                raise ValueError("Invalid screen capture.")
            return image
        original = capture()
        rows = json.loads(subprocess.check_output(
            ['swift', Path(__file__).with_name('mac_playlist.swift'), scaled], timeout=60))
        point = locate(rows, title, region)
        if window() != bounds or capture() != original:
            raise ValueError('Engine DJ sidebar changed during OCR.')
    return pid, point


def run(args):
    cfg = AppConfig.load(Path('config.json'))
    db = Path(cfg.inventory_database)
    folder = args.folder.absolute()
    if cfg.target_playlist != args.playlist or not folder.is_dir() or folder.is_symlink():
        raise ValueError('Check the configured playlist and folder.')
    with batch_lock(Path(str(db)+'.import')/'batch.lock'):
        h = local_hierarchy(cfg, db)
        action = select(h, folder)
        validate_source(action, h.mapper, db, cfg)
        pid, point = target(args.playlist)
        print(folder, '->', args.playlist, point, flush=True)
        if not args.drop:
            return
        current = local_hierarchy(cfg, db)
        if current.root != h.root or current.library_ids != h.library_ids or select(current, folder) != action:
            raise ValueError('Import plan changed.')
        validate_source(action, current.mapper, db, cfg)
        from mac_drag import drag
        drag(folder, pid, point)
        for _ in range(30):
            time.sleep(.5)
            after = local_hierarchy(cfg, db)
            if (after.library_ids == h.library_ids and after.root == h.root
                    and all(after.verified(row) for row in action['rows'])):
                print('Verified direct memberships:', len(action['rows']), after.plan()[0])
                return
        raise RuntimeError('Unconfirmed drop. Check Preview before any further action.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('playlist')
    parser.add_argument('--drop', action='store_true')
    args = parser.parse_args()
    if sys.platform != 'darwin':
        parser.error('Requires macOS.')
    run(args)
