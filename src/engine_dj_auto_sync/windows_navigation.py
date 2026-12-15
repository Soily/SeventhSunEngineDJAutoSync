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
from engine_dj_auto_sync.navigation import Frame, Navigator, Row, StaleFrame, TreeModel, pillow_profile
from engine_dj_auto_sync.navigation_trace import record_if_requested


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
            if model.ids(candidate) or candidate.text.casefold() == 'collection':
                edge = _caption_edge(image, region, row)
                if edge is not None:
                    row = Row(candidate.text, edge, row.y, row.point, raw=r)
        rows.append(row)
    return tuple(sorted(rows, key=lambda row: row.y))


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
        fresh=self.observe()
        hits=[r for r in fresh.rows if abs(r.y-row.y)<=4]
        return fresh,hits[0] if reply.get('matched') and len(hits)==1 else None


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
