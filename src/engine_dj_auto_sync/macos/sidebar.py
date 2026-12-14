"""Measure the real divider and widen it without relying on fixed pixel widths."""
from pathlib import Path
import tempfile
import time

from ..sidebar_layout import qt_divider
from .vision import capture, label_key, window


def measure(bounds, read):
    """Return (viewport, verified divider). The old OCR estimate is a fallback
    for navigation only, never permission to drag a potentially wrong control.
    """
    _,x,y,w,h=bounds
    header,_=read((x,y+170,w,110))
    previews=[r for r in header if label_key(r['text'])=='preview' and r['confidence']>=.9]
    numbers=[r for r in header if r['text'].strip()=='#' and r['confidence']>=.9]
    approx=265
    if len(previews)==1:
        preview=previews[0]
        preview_left=round(preview['point'][0]-x-preview.get('width',0)*w/2)
        approx=preview_left-12
        # '#' is immediately right of the sidebar; the Preview column's own
        # divider must not be mistaken for the sidebar splitter.
        if len(numbers)==1:
            number=numbers[0]
            number_left=round(number['point'][0]-x-number.get('width',0)*w/2)
            lo,hi=number_left-35,number_left-2
        else:
            lo,hi=preview_left-85,preview_left-15
        lo=max(65,lo); hi=min(w-120,hi)
        if hi>lo:
            strip_left=lo-4; strip_width=hi-lo+9; height=h-380
            if height>=40:
                region=(x+strip_left,y+270,strip_width,height)
                with tempfile.TemporaryDirectory() as tmp:
                    raw=Path(tmp)/'divider.png'
                    capture(region,raw)
                    seam=qt_divider(raw.read_bytes(),strip_width,height,lo-strip_left,hi-strip_left)
                if seam is not None:
                    width=strip_left+seam
                    return (x,y+270,width,height),True
    return (x,y+270,max(265,min(approx,w-200)),h-380),False


def widen(bounds, read, frame, width, guard, verify):
    """Return newly measured geometry even when resize was not possible."""
    from .removal import drag_sidebar
    current,verified=measure(bounds,read)
    if current!=frame.region or not verified:
        return current
    pid,x,y,w,h=bounds
    target=min(current[0]+width,x+int(w*.6),x+w-550)
    right=current[0]+current[2]
    if target-right<12:
        return current
    guard(); verify(frame.token)
    if window()!=bounds:
        raise ValueError('Engine DJ window changed before sidebar resize.')
    # Drag the seam near the top of the library, not a playlist caption or
    # a column header. The seam was measured over the full visible height.
    start=(right,current[1]+12)
    end=(target,start[1])
    drag_sidebar(pid,start,end,guard=guard)
    time.sleep(.35)
    guard()
    if window()!=bounds:
        raise ValueError('Engine DJ window changed during sidebar resize.')
    return measure(bounds,read)[0]
