"""Vision recognition of a visible, unique Engine DJ playlist."""
import json
from pathlib import Path
import re
import subprocess
import sys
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



def sidebar_key(text):
    value = label_key(text)
    return 'collection' if value == 'v collection' else value


def truncated_playlist_matches(caption, names):
    parts = re.split(r'\.{3}|…', sidebar_key(caption))
    if len(parts) != 2 or not all(part.strip() for part in parts):
        return []
    # Vision can read the two lowercase Ls in a clipped caption as capital Is.
    prefix, suffix = (part.replace('i', 'l') for part in parts)
    matches = []
    for name in names:
        key = sidebar_key(name).replace('i', 'l')
        if len(key) > len(prefix) + len(suffix) and key.startswith(prefix) and key.endswith(suffix):
            matches.append(name)
    return matches


def expand_to(read, verify, click, region, navigation, *, allow_truncated_leaf=False):
    """Reveal a verified, unique destination without selecting a track.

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

    def find(node):
        if not node['unique']:
            return None
        hits = [r for r in rows if sidebar_key(r['text']) == sidebar_key(node['name'])]
        if len(hits) > 1 or (hits and hits[0]['confidence'] < .9):
            raise ValueError(f'Ambiguous visible playlist: {node["name"]}')
        return hits[0] if hits else None

    def left(row):
        if 'width' not in row or not 0 < row['width'] <= 1:
            raise ValueError('Missing playlist disclosure geometry.')
        return row['point'][0] - row['width'] * region[2] / 2

    def branch_rows(parent):
        edge = left(parent)
        below = sorted((r for r in rows if r['point'][1] > parent['point'][1]),
                       key=lambda r: r['point'][1])
        for row in below:
            if 'width' not in row:
                continue
            if left(row) <= edge + 4:
                break
            yield row

    for _ in chain:
        collection = find(root)
        if collection is None:
            raise ValueError('Collection heading not visible.')
        target = find(leaf)
        if target is not None:
            if target['point'][1] <= collection['point'][1]:
                raise ValueError('Destination not visible under Collection.')
            verify(view)
            return target, view
        # Folder removal verifies the full name and track count after selecting
        # this candidate. Require a visible real parent with known DB children.
        if allow_truncated_leaf and len(navigation) > 1:
            parent_node = navigation[-2]
            parent = find(parent_node)
            if parent is not None and parent['point'][1] > collection['point'][1]:
                candidates = []
                for row in branch_rows(parent):
                    matches = truncated_playlist_matches(row['text'], parent_node.get('children', []))
                    if leaf['name'] in matches:
                        if matches != [leaf['name']] or row['confidence'] < .9:
                            raise ValueError(f'Ambiguous clipped playlist: {leaf["name"]}')
                        candidates.append(row)
                if len(candidates) > 1:
                    raise ValueError(f'Ambiguous clipped playlist: {leaf["name"]}')
                if candidates:
                    verify(view)
                    return candidates[0], view
        # Start at the deepest visible globally unique ancestor. A unique
        # destination can be verified without guessing among identical names.
        for i in range(len(chain)-2, -1, -1):
            parent = find(chain[i])
            if parent is not None and parent['point'][1] >= collection['point'][1]:
                break
        else:
            raise ValueError('No verified visible playlist ancestor.')
        node, child = chain[i], chain[i+1]
        if i in expanded:
            raise ValueError(f'Playlist not revealed after expanding {node["name"]}.')
        # If a known child is visible, the parent is already expanded. Do not
        # collapse it just because the desired child is outside the viewport.
        children = {sidebar_key(name) for name in node.get('children', [])}
        edge = left(parent)
        for r in branch_rows(parent):
            if sidebar_key(r['text']) in children:
                raise ValueError(f'Playlist branch {node["name"]} already open; destination not visible.')
        # Vision may include the triangle in its bounding box. Otherwise the
        # disclosure is just to the left of the measured caption's left edge.
        text = parent['text'].strip()
        has_glyph = text.casefold() != sidebar_key(text)
        point = (round(edge + 5 if has_glyph else edge - 12), parent['point'][1])
        x,y,w,h = region
        if not (x <= point[0] < x+w and y <= point[1] < y+h):
            raise ValueError('Disclosure outside Engine DJ sidebar.')
        verify(view)
        click(point)
        expanded.add(i)
        time.sleep(.45)
        rows, view = read(region)
        revealed = find(child)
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


def target(title, navigation=None):
    activate_engine()
    time.sleep(.6)
    pid, x, y, width, height = window()
    if width < 600 or height < 500:
        raise ValueError('Enlarge Engine DJ first.')
    region = (x, y + 270, 265, height - 380)
    def read(region):
        with tempfile.TemporaryDirectory() as tmp:
            raw, scaled = Path(tmp)/'sidebar.png', Path(tmp)/'vision.png'
            digest = capture(region, raw)
            subprocess.run(['sips', '-Z', str(min(4096, 4*max(region[2:]))), raw, '--out', scaled],
                           check=True, timeout=10, stdout=subprocess.DEVNULL)
            rows = recognize(scaled)
            for row in rows:
                row['point'] = (round(x + row['x']*region[2]), round(region[1] + row['y']*region[3]))
            return rows, (region, digest)
    if navigation:
        # Import and removal use the same guarded disclosure navigation.
        from .removal import click
        row, (_, digest) = expand_to(read, lambda v: check_target(pid, *v),
                                     lambda point: click(pid, point), region, navigation)
        point = row['point']
    else:
        rows, (_, digest) = read(region)
        point = locate(rows, title, region)
    return pid, point, region, digest
