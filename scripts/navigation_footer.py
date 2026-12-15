"""Compatibility entry point; the production and probe verifier is shared."""
from pathlib import Path
import sys

# Also support direct execution from a source checkout with the installed
# embedded interpreter, without importing an older installed verifier.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from engine_dj_auto_sync.windows_footer import main, recover_footer

if __name__ == '__main__':
    raise SystemExit(main())
