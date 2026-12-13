"""Capture the interactive desktop or just the track table for OCR."""
import json
import sys
import traceback
from pathlib import Path
from datetime import datetime


def capture(region=None):
    from PIL import ImageGrab
    import ctypes
    user = ctypes.windll.user32
    try:
        user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        if not user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
            user.SetProcessDPIAware()
    except AttributeError:
        user.SetProcessDPIAware()
    if region is None:
        return ImageGrab.grab(all_screens=True).convert('RGB')
    origin = (user.GetSystemMetrics(76), user.GetSystemMetrics(77))
    desktop = ImageGrab.grab(all_screens=True)
    return crop_table(desktop, origin, region)


def crop_table(desktop, origin, region):
    from PIL import Image
    x, y, width, height, out_width, out_height = region
    left, top = x - origin[0], y - origin[1]
    if (min(width, height, out_width, out_height) <= 0 or min(left, top) < 0
            or left + width > desktop.width or top + height > desktop.height):
        raise ValueError(f'Table {region[:4]} outside virtual desktop {origin} {desktop.size}.')
    table = desktop.crop((left, top, left + width, top + height)).convert('RGB')
    if all(low == high for low, high in table.getextrema()):
        raise ValueError('Table image is blank. Check the visible interactive desktop.')
    return table.resize((out_width, out_height), Image.Resampling.BICUBIC)


def main(args):
    output, result = map(Path, args[:2])
    try:
        region = tuple(map(int, args[2:])) if args[2:] else None
        image = capture(region)
        image.save(output, format='PNG')
        extrema = image.getextrema()
        info = dict(success=True, timestamp=datetime.now().isoformat(), width=image.width,
                    height=image.height, bytes=output.stat().st_size,
                    black_screen=all(high == 0 for low, high in extrema),
                    uniform_screen=all(low == high for low, high in extrema))
    except Exception:
        info = dict(success=False, error=traceback.format_exc())
    tmp = result.with_suffix('.tmp')
    tmp.write_text(json.dumps(info, indent=2), encoding='utf-8')
    tmp.replace(result)


if __name__ == '__main__':
    main(sys.argv[1:])
