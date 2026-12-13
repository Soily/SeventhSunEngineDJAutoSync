"""Capture the interactive desktop, not the SSH session."""
import json
import sys
import traceback
from pathlib import Path
from datetime import datetime

output, result = map(Path, sys.argv[1:3])
try:
    from PIL import ImageGrab
    image = ImageGrab.grab(all_screens=True).convert('RGB')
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
