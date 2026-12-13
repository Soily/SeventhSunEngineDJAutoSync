"""Vision recognition of a visible, unique Engine DJ playlist."""
import json
from pathlib import Path
import subprocess
import tempfile
import time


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


def window():
    output = subprocess.check_output(['osascript', '-e', '''
tell application "System Events" to tell process "Engine DJ"
    if not frontmost then error "Engine DJ lost focus"
    return {unix id, position of window 1, size of window 1}
end tell'''], text=True, timeout=8)
    return tuple(map(int, output.split(',')))


def capture(region, raw):
    from PySide6.QtGui import QImage
    from hashlib import sha256
    subprocess.run(['screencapture', '-x', '-R' + ','.join(map(str, region)), raw],
                   check=True, timeout=10)
    image = QImage(str(raw))
    if image.isNull():
        raise ValueError('Screen capture failed. Check Screen Recording permission.')
    return sha256(image.constBits()).hexdigest()


def check_target(pid, region, digest):
    with tempfile.TemporaryDirectory() as tmp:
        if window()[0] != pid or capture(region, Path(tmp)/'check.png') != digest:
            raise ValueError('Engine DJ sidebar changed during recognition.')


def target(title):
    subprocess.run(['osascript', '-e', 'tell application "Engine DJ" to activate'],
                   check=True, timeout=10)
    time.sleep(.6)
    pid, x, y, width, height = window()
    if width < 600 or height < 500:
        raise ValueError('Enlarge Engine DJ first.')
    region = (x, y + 270, 265, height - 380)
    with tempfile.TemporaryDirectory() as tmp:
        raw, scaled = Path(tmp)/'sidebar.png', Path(tmp)/'vision.png'
        digest = capture(region, raw)
        subprocess.run(['sips', '-Z', str(4*max(region[2:])), raw, '--out', scaled],
                       check=True, timeout=10, stdout=subprocess.DEVNULL)
        rows = json.loads(subprocess.check_output(
            ['swift', Path(__file__).with_name('mac_playlist.swift'), scaled], timeout=60))
        point = locate(rows, title, region)
    return pid, point, region, digest
