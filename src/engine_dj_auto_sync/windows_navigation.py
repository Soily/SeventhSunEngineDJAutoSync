"""Line protocol for the Windows native input/OCR adapter.

The native PowerShell worker keeps ownership of desktop actions. This process
runs only the same Python controller used by macOS, with no GUI input itself.
"""
import base64
import json
from pathlib import Path
import sys
from statistics import median

# Also works in an uninstalled src checkout and the embedded installer runtime.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine_dj_auto_sync.navigation import Frame, Navigator, Row, StaleFrame, TreeModel, compact, label, pillow_profile, reacquire_confirmed_row
from engine_dj_auto_sync.navigation_trace import record_if_requested
from engine_dj_auto_sync.ocr_name_matcher import footer_matches


def receive():
    line = sys.stdin.readline()
    if not line:
        raise EOFError('Windows navigation adapter disconnected.')
    return json.loads(base64.b64decode(line).decode('utf-8'))


def send(message):
    print(json.dumps(message, ensure_ascii=True), flush=True)


def exchange(op, **payload):
    send(dict(op=op, **payload))
    reply=receive()
    if 'error' in reply:
        detail=reply['error']
        if detail.startswith(('Navigation frame changed','Navigation frame or sidebar geometry changed','Sidebar geometry changed')):
            raise StaleFrame(detail)
        raise ValueError(detail)
    return reply


def _chevron(mask):
    """An open right/down disclosure has its tip in the middle, not a stem."""
    height, width = len(mask), len(mask[0])
    if height < 5 or width < 3 or not .3 <= width / height <= 2.5:
        return False
    # Reject letters with forks or stems, rather than only testing the
    # centroid curve. A disclosure stroke is thin and contiguous per scanline.
    for line in mask:
        ink = [i for i, on in enumerate(line) if on]
        if ink and (ink[-1] - ink[0] + 1 != len(ink) or len(ink) > max(3, width * .5)):
            return False
    centres = [sum(i for i, on in enumerate(line) if on) / sum(line)
               for line in mask if any(line)]
    if len(centres) < 5:
        return False
    third = max(1, len(centres) // 3)
    top = median(centres[:third]); mid = median(centres[third:-third]); bottom = median(centres[-third:])
    return mid - max(top, bottom) >= max(1, (width - 1) * .22) and abs(top - bottom) <= max(1, width * .35)


def _caption_edge(image, region, row):
    """Locate a detached visual chevron at the left of the OCR row.

    Use the original pixels, not the OCR spelling of the icon. A genuine
    initial letter has neither the chevron shape nor the control-to-text gap.
    """
    x, y = round(row.x - region[0]), round(row.y - region[1])
    right = min(image.width, max(x + 36, round(row.point[0] - region[0]) + 8))
    left, top, bottom = max(0, x - 3), max(0, y - 12), min(image.height, y + 13)
    if right <= left or bottom <= top:
        return None
    strip = image.crop((left, top, right, bottom))
    pixels = list(strip.tobytes())
    bg = median(pixels); peak = max(pixels)
    if peak - bg < 40:
        return None
    threshold = bg + max(30, (peak - bg) * .45)
    active = [[strip.getpixel((i, j)) >= threshold for i in range(strip.width)] for j in range(strip.height)]
    columns = [i for i in range(strip.width) if any(line[i] for line in active)]
    if not columns or abs(left + columns[0] - x) > 5:
        return None
    first = columns[0]; last = first; next_col = None
    for col in columns[1:]:
        if col > last + 1:
            next_col = col; break
        last = col
    if next_col is None:
        return None
    glyph = [line[first:last + 1] for line in active]
    ink = [i for i, line in enumerate(glyph) if any(line)]
    if not ink:
        return None
    glyph = glyph[ink[0]:ink[-1] + 1]
    if next_col - last - 1 < max(4, round(len(glyph) * .5)):
        return None
    if not (_chevron(glyph) or _chevron(list(zip(*glyph)))):
        return None
    return region[0] + left + next_col


def _single_edit(a, b):
    """One substitution, insertion or deletion, not a similarity threshold."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    return a[first:] == b[first + 1:]


def _recover_intermediate(rows, image, region, model):
    """Recover a misspelled *navigation-only* ancestor with local tree evidence.

    Never turn approximate OCR into an operation target. Require a recognized
    parent directly above the row, real indentation, a single matching catalog
    identity, and a unique intermediate node on the requested path. Native
    coordinates and text remain unchanged in raw for frame verification.
    """
    if model is None or len(rows) < 2:
        return rows
    gaps = [b.y-a.y for a,b in zip(rows, rows[1:]) if b.y>a.y]
    if not gaps:
        return rows
    pitch = median(gaps)
    for node in model.path[1:-1]:
        cid = node['id']
        if not node.get('unique') or any(cid in model.ids(r) for r in rows):
            continue
        pid = model.tree[cid][1]
        if not pid in model.tree or model.children[pid] != {cid}:
            # A sole database child and a visible adjacent row establish the
            # identity independently of the OCR spelling. Other sibling
            # layouts require stronger evidence, not a guessed fuzzy match.
            continue
        if sum(model.ids(r) == {pid} for r in rows) != 1:
            continue
        for i in range(1, len(rows)):
            parent, row = rows[i-1:i+1]
            if model.ids(parent) != {pid} or model.ids(row):
                continue
            if not .65*pitch <= row.y-parent.y <= 1.35*pitch:
                continue
            caption, x = row.text, row.x
            parts = caption.split(maxsplit=1)
            if len(parts) == 2 and len(parts[0]) <= 4:
                edge = _caption_edge(image, region, row)
                if edge is not None:
                    caption, x = parts[1], edge
            if not 4 < x-parent.x <= pitch:
                continue
            spelling = label(caption)
            if len(spelling) < 6 or not _single_edit(spelling, label(node['name'])):
                continue
            matches = {identity for name, ids in model.names.items()
                       if name == spelling or _single_edit(spelling, name)
                       for identity in ids}
            if matches != {cid}:
                continue
            rows[i] = Row(node['name'], x, row.y, row.point, raw=row.raw)
    return rows


def _recover_bracketed_captions(rows, model):
    """Repair a bracket glyph only between independently identified siblings.

    This is local identity evidence, not approximate matching of arbitrary
    playlist names. The same full caption can exist in unrelated branches.
    Exact catalog text always wins; competing names in this branch do not.
    """
    if model is None or len(rows) < 3:
        return rows
    gaps = [b.y-a.y for a,b in zip(rows, rows[1:]) if b.y>a.y]
    if not gaps:
        return rows
    pitch = median(gaps)
    originals = [model.ids(row) for row in rows]
    counts = {}
    for ids in originals:
        for identity in ids:
            counts[identity] = counts.get(identity, 0) + 1
    result = list(rows)
    for index in range(1, len(rows)-1):
        if originals[index] or len(originals[index-1]) != 1 or len(originals[index+1]) != 1:
            continue
        left, right = next(iter(originals[index-1])), next(iter(originals[index+1]))
        if left == right or counts[left] != 1 or counts[right] != 1:
            continue
        parent = model.tree[left][1]
        if parent != model.tree[right][1] or parent not in model.tree:
            continue
        before, row, after = rows[index-1:index+2]
        if any(abs(other.x-row.x)>5 or not .65*pitch <= abs(other.y-row.y) <= 1.35*pitch
               for other in (before,after)):
            continue
        spelling = compact(row.text)
        candidates = []
        for identity in model.children[parent]-{left,right}:
            canonical = model.tree[identity][0]
            expected = compact(canonical)
            if len(expected) != len(spelling):
                continue
            changes = [(a,b) for a,b in zip(spelling,expected) if a != b]
            if len(changes) == 1 and changes[0][0] in 'il|' and changes[0][1] in '[]':
                candidates.append(canonical)
        if len(candidates) == 1:
            result[index] = Row(candidates[0], row.x, row.y, row.point, raw=row.raw)
    return result


def _recover_sibling_captions(rows, image, region, model):
    """Resolve systematic OCR substitutions inside a proven sibling run.

    WinRT can read the same glyph as another character across a whole frame.
    Exact catalog captions always win. Use the observed s/e or comma/stroke confusion only
    when the resulting catalog caption is unambiguous and two independently
    recognized, distinct siblings prove the parent and indentation of the run.
    No inferred row can serve as one of those independent anchors.
    """
    if model is None or len(rows) < 3:
        return rows
    gaps = [b.y-a.y for a,b in zip(rows, rows[1:]) if b.y>a.y]
    if not gaps:
        return rows
    pitch = median(gaps)
    originals = [model.ids(row) for row in rows]
    counts = {}
    for ids in originals:
        for identity in ids:
            counts[identity] = counts.get(identity, 0) + 1
    # Index once per observation; exact spellings retain priority, even when
    # a real caption also happens to resemble another misread caption.
    folded = {}
    separators = {}
    for name in model.names:
        folded.setdefault(name.replace('s', 'e'), []).append(name)
        # A thin punctuation glyph before a word boundary is sometimes read
        # as a vertical stroke. Index exactly one comma substitution, not
        # arbitrary edit-distance matches or changes to the source name.
        for index in range(len(name)-1):
            if name[index:index+2] == ', ':
                for glyph in 'il|':
                    spelling = name[:index] + glyph + name[index+1:]
                    separators.setdefault(spelling, set()).add(name)
    candidates = []
    separator_rows = set()
    for row, ids in zip(rows, originals):
        if ids:
            candidates.append((row, ids)); continue
        caption, x = row.text, row.x
        parts = caption.split(maxsplit=1)
        if len(parts) == 2 and len(parts[0]) <= 4:
            edge = _caption_edge(image, region, row)
            if edge is not None:
                caption, x = parts[1], edge
        spelling = label(caption)
        names = [name for name in folded.get(spelling.replace('s', 'e'), ())
                 if len(name) == len(spelling) and
                 all(a == b or (a == 'e' and b == 's') for a,b in zip(spelling,name))]
        names = set(names) | separators.get(spelling, set())
        if len(names) != 1 or len(spelling) < 4:
            candidates.append((row,set())); continue
        chosen = next(iter(names))
        if chosen in separators.get(spelling, ()):
            separator_rows.add(len(candidates))
        ids = model.names[chosen]
        # Use a catalog spelling but preserve the exact native OCR and click
        # coordinates for the final native frame verification.
        canonical = model.tree[min(ids)][0]
        candidates.append((Row(canonical,x,row.y,row.point,raw=row.raw),ids))
    result = list(rows)
    for index,(row, ids) in enumerate(candidates):
        if originals[index] or not ids:
            continue
        proven = []
        for parent in {model.tree[identity][1] for identity in ids}:
            if parent not in model.tree or len(ids & model.children[parent]) != 1:
                continue
            anchors = set()
            for direction in (-1,1):
                j, previous = index+direction, row
                while 0 <= j < len(rows):
                    neighbor, neighbor_ids = candidates[j]
                    local_ids = neighbor_ids & model.children[parent]
                    if (abs(neighbor.x-row.x)>5 or
                            not .65*pitch <= abs(neighbor.y-previous.y) <= 1.35*pitch):
                        break
                    if len(local_ids) != 1:
                        # An unreadable, equally indented row does not break
                        # the physical sibling run. It supplies no identity
                        # evidence; stop at any recognized competing branch.
                        if index not in separator_rows or neighbor_ids:
                            break
                        previous = neighbor
                        j += direction
                        continue
                    if len(originals[j]) == 1:
                        identity = next(iter(originals[j]))
                        if counts[identity] == 1 and identity in local_ids:
                            anchors.add(identity)
                    previous = neighbor
                    j += direction
            if len(anchors) >= 2:
                proven.append(parent)
        # A visible expanded intermediate branch can also identify itself
        # through two consecutive, exact direct children at the next depth.
        # Do not require its own siblings to be visible above the viewport.
        if index+2 < len(rows):
            first, second = rows[index+1:index+3]
            child_ids = originals[index+1:index+3]
            if (all(len(values)==1 for values in child_ids)
                    and all(.65*pitch <= gap <= 1.35*pitch
                            for gap in (first.y-row.y,second.y-first.y))
                    and 4 < first.x-row.x <= pitch and abs(second.x-first.x)<=5):
                a,b = (next(iter(values)) for values in child_ids)
                parent = model.tree[a][1]
                if (a!=b and counts[a]==counts[b]==1 and model.tree[b][1]==parent
                        and parent in ids and parent in {n['id'] for n in model.path[:-1]}):
                    scope = model.tree[parent][1]
                    if scope not in proven:
                        proven.append(scope)
        if len(proven) == 1:
            result[index] = row
    return result


def observed_rows(data, model):
    """Remove an OCR prefix only with catalog and visual disclosure evidence.

    Preserve the original native row for the final native frame/row check.
    This is not a fuzzy match or a change to the playlist identity.
    """
    from PIL import Image
    region = data['region']
    with Image.open(data['image']) as captured:
        image = captured.convert('L')
    rows = []
    for r in data['rows']:
        row = Row(r['text'], r['x'], r['y'], tuple(r['point']), raw=r)
        parts = row.text.split(maxsplit=1)
        if model is not None and not model.ids(row) and len(parts) == 2 and len(parts[0]) <= 4:
            candidate = Row(parts[1], row.x, row.y, row.point, raw=r)
            if (model.ids(candidate) or model.ocr_matcher.candidate(candidate.text) is not None
                    or candidate.text.casefold() == 'collection'):
                edge = _caption_edge(image, region, row)
                if edge is not None:
                    row = Row(candidate.text, edge, row.y, row.point, raw=r)
        rows.append(row)
    rows.sort(key=lambda row: row.y)
    bracketed = _recover_bracketed_captions(rows, model)
    siblings = _recover_sibling_captions(rows, image, region, model)
    # Do not let a local glyph-recovery heuristic overwrite an independent
    # globally unique target hypothesis before native selection confirmation.
    leaf_id=model.path[-1]['id'] if model is not None else None
    rows = [original if model is not None and model.ocr_matcher.candidate(original.text)==leaf_id
            else fixed if fixed != original else sibling
            for original,fixed,sibling in zip(rows,bracketed,siblings)]
    return tuple(_recover_intermediate(rows, image, region, model))


class WindowsAdapter:
    def __init__(self, model=None):
        self.model = model

    def image_bytes(self,frame):
        return self.image_path.read_bytes()

    def observe(self):
        data=exchange('observe')
        region=tuple(data['region'])
        self.image_path=Path(data['image'])
        profile=pillow_profile(self.image_path,region[3])
        rows=observed_rows(data,self.model)
        return Frame(rows,profile,region,data['token'])

    def verify(self, frame):
        exchange('verify',token=frame.token,region=frame.region)

    def scroll(self,frame,direction,notches):
        exchange('scroll',token=frame.token,region=frame.region,direction=direction,notches=notches)

    def resize(self,frame,width):
        exchange('resize',token=frame.token,region=frame.region,width=width)

    def expand(self,frame,row):
        exchange('expand',token=frame.token,region=frame.region,point=row.point)

    def confirm(self,frame,row,name):
        reply=exchange('confirm',token=frame.token,region=frame.region,point=row.point,name=name)
        reads=[r['lines'] for r in reply.get('footer_reads', [])]
        matched=footer_matches(self.model.ocr_matcher,self.model.path[-1]['id'],reads)
        send(dict(op='log',message=f'Footer confirmation: {matched}; OCR={reads!r}'))
        return reacquire_confirmed_row(self,frame,row,name,matched,4)


def main():
    try:
        path=receive()['navigation']
        report=lambda message:send(dict(op='log',message=message))
        model=TreeModel(path)
        adapter=record_if_requested(WindowsAdapter(model),path,report)
        frame,row=Navigator(model,adapter,report).locate()
        # Native validation must use exactly the unmodified OCR observation.
        native=row.raw
        send(dict(op='result',token=frame.token,point=native['point'],x=native['x'],y=native['y'],text=native['text']))
    except (ValueError,RuntimeError,OSError,EOFError,KeyError) as error:
        send(dict(op='failed',message=str(error)))
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
