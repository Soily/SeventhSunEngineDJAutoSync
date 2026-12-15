"""Platform hooks for the interactive service. Scanning is independent."""
import sys


def prepare_engine(config, log):
    if sys.platform == 'win32':
        from .windows_startup import prepare_engine as prepare
        prepare(config, log)
        # Observe input during paused mode and the initial music scan, rather
        # than starting the idle clock only when the first delivery is due.
        if config.minimum_idle_seconds:
            from .windows_activity import activity_snapshot
            try:
                activity_snapshot()
            except RuntimeError as exc:
                log.warning('Windows input observer: %s', exc)
            else:
                log.info('Windows input observer active; AutoSync input excluded.')
    elif sys.platform == 'darwin':
        from .macos.startup import prepare_engine as prepare
        prepare(config, log)


def desktop_block_reason(idle_seconds):
    if sys.platform == 'win32':
        from .windows_desktop import desktop_block_reason as reason
        return reason(idle_seconds)
    if sys.platform == 'darwin':
        from .macos.backend import desktop_block_reason as reason
        return reason(idle_seconds)
    return 'Monitoring only. Native Engine DJ delivery is unavailable on this platform.'


def session_id(pid):
    if sys.platform != 'win32':
        return None
    import ctypes
    session = ctypes.c_uint()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)):
        raise ctypes.WinError()
    return session.value


def require_desktop():
    import os
    if session_id(os.getpid()) == 0:
        raise RuntimeError('Windows session 0 has no interactive desktop. Start AutoSync '
                           'from the laptop or RDP, or run scripts\\Open-Dashboard.ps1 via SSH.')


def check_owner(pid):
    import os
    current = session_id(os.getpid())
    if current is not None:
        owner = session_id(pid)
        if current != owner:
            raise RuntimeError(f'AutoSync PID {pid} is in Windows session {owner}. '
                               f'This desktop is session {current}. Exit safely in the original session.')
