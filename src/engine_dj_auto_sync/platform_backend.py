"""Platform hooks for the interactive service. Scanning is independent."""
import sys


def prepare_engine(config, log):
    if sys.platform == 'win32':
        from .windows_startup import prepare_engine as prepare
        prepare(config, log)


def desktop_block_reason(idle_seconds):
    if sys.platform == 'win32':
        from .windows_desktop import desktop_block_reason as reason
        return reason(idle_seconds)
    return 'Monitoring only. Native Engine DJ delivery is unavailable on this platform.'
