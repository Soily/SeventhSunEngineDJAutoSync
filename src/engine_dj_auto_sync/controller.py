"""Per-user ownership of the continuous Engine DJ controller across profiles."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import sys


class ControllerUnavailable(OSError):
    """The shared controller lease could not be acquired."""


def controller_path():
    if sys.platform == 'win32':
        local = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
        return local / 'SeventhSunStudio' / 'EngineDJAutoSync' / 'controller.lock'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Caches' / 'SeventhSunAutoSync-controller.lock'
    return Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'SeventhSunStudio' / 'EngineDJAutoSync' / 'controller.lock'


@contextmanager
def controller_lease():
    # Separate from inventory locks and the per-operation native desktop lock.
    # The OS releases ownership on exit/crash; the file itself is never deleted.
    from .engine_import import batch_lock
    path = controller_path()
    with ExitStack() as stack:
        try:
            stack.enter_context(batch_lock(path))
        except OSError as error:
            raise ControllerUnavailable(
                f'Cannot acquire shared Engine DJ controller ({path}): {error}. '
                'If another AutoSync profile is running, exit it safely first.'
            ) from error
        yield
