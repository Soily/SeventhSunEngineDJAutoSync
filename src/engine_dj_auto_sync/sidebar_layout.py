"""Layout policy independent of desktop input. Clipping is evidence, not identity."""
import re
from statistics import median


def requested_width(model, frame):
    """Estimate needed space only for visible, explicitly shortened DB labels.

    Never resize because OCR missed a row or because a real caption contains
    literal dots. An ambiguous abbreviation may justify more space, never a click.
    """
    from .navigation import compact
    # The current view is already sufficient for a fully visible unique goal.
    if model.unique(frame, model.path[-1]) is not None:
        return None
    left, _, width, _ = frame.region
    names = model.compact_names.keys()
    wanted = []
    for row in frame.rows:
        text = compact(row.text)
        if row.confidence < .9 or model.ids(row):
            continue
        parts = re.split(r'…|\.{3,}', text)
        if len(parts) != 2 or not parts[0] or len(''.join(parts)) < 4:
            continue
        prefix, suffix = parts
        candidates = [name for name in names if name.startswith(prefix)
                      and name.endswith(suffix) and len(name) > len(prefix)+len(suffix)]
        if not candidates or text in names:
            continue
        # Character widths vary: leave margin, re-observe instead of trusting
        # this estimate. Use the actual observed text span (center vs left).
        visible = len(prefix)+len(suffix)
        span = max(24, 2*(row.point[0]-row.x))
        estimate = row.x-left + span*min(len(n) for n in candidates)/visible + 36
        wanted.append(max(width+max(64, width//4), round(estimate)))
    return max(wanted) if wanted else None


def divider_column(rows, lo, hi):
    """Locate a single narrow dark vertical seam between panes.

    Rows are logical grayscale pixels from a strip crossing the expected
    separator. Do not select one of several equally plausible table borders.
    """
    if not rows or len(rows)<20 or not rows[0]:
        return None
    width=len(rows[0]); sample=rows[::max(1,len(rows)//160)]
    candidates=[]
    for x in range(max(3,lo), min(width-3,hi+1)):
        differences=[min(row[x-3],row[x+3])-row[x] for row in sample]
        score=sum(d>=3 for d in differences)/len(differences)
        if score>=.72 and median(differences)>=3:
            candidates.append((x,score,median(differences)))
    if not candidates:
        return None
    groups=[]
    for item in candidates:
        if not groups or item[0]>groups[-1][-1][0]+2:
            groups.append([])
        groups[-1].append(item)
    if len(groups)!=1 or groups[0][-1][0]-groups[0][0][0]>5:
        return None
    return max(groups[0],key=lambda item:(item[1],item[2]))[0]


def qt_divider(data, width, height, lo, hi):
    from PySide6.QtGui import QImage
    image=QImage.fromData(data)
    if image.isNull():
        return None
    image=image.scaled(width,height).convertToFormat(QImage.Format.Format_Grayscale8)
    raw=bytes(image.constBits()); stride=image.bytesPerLine()
    return divider_column([raw[y*stride:y*stride+width] for y in range(height)],lo,hi)
