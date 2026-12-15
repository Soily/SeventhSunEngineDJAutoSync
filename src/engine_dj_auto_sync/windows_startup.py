"""Opt-in per-session display mode and Engine DJ startup; no global Qt or security changes."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import time


class DEVMODE(c.Structure):
    _fields_ = [
        ('dmDeviceName', w.WCHAR * 32), ('dmSpecVersion', w.WORD),
        ('dmDriverVersion', w.WORD), ('dmSize', w.WORD), ('dmDriverExtra', w.WORD),
        ('dmFields', w.DWORD), ('dmPositionX', w.LONG), ('dmPositionY', w.LONG),
        ('dmDisplayOrientation', w.DWORD), ('dmDisplayFixedOutput', w.DWORD),
        ('dmColor', w.SHORT), ('dmDuplex', w.SHORT), ('dmYResolution', w.SHORT),
        ('dmTTOption', w.SHORT), ('dmCollate', w.SHORT), ('dmFormName', w.WCHAR * 32),
        ('dmLogPixels', w.WORD), ('dmBitsPerPel', w.DWORD), ('dmPelsWidth', w.DWORD),
        ('dmPelsHeight', w.DWORD), ('dmDisplayFlags', w.DWORD), ('dmDisplayFrequency', w.DWORD),
        ('dmICMMethod', w.DWORD), ('dmICMIntent', w.DWORD), ('dmMediaType', w.DWORD),
        ('dmDitherType', w.DWORD), ('dmReserved1', w.DWORD), ('dmReserved2', w.DWORD),
        ('dmPanningWidth', w.DWORD), ('dmPanningHeight', w.DWORD),
    ]


def choose_mode(modes, resolution):
    width, height = resolution
    candidates = [m for m in modes if (m.dmPelsWidth, m.dmPelsHeight, m.dmBitsPerPel) == (width, height, 32)]
    return min(candidates, key=lambda m: abs(m.dmDisplayFrequency - 60), default=None)


def display_resolutions():
    user = c.WinDLL('user32', use_last_error=True)
    resolutions = set()
    index = 0
    while True:
        mode = DEVMODE()
        mode.dmSize = c.sizeof(DEVMODE)
        if not user.EnumDisplaySettingsW(None, index, c.byref(mode)):
            return sorted(resolutions, reverse=True)
        if mode.dmBitsPerPel == 32:
            resolutions.add((mode.dmPelsWidth, mode.dmPelsHeight))
        index += 1


def set_resolution(resolution):
    u = c.WinDLL('user32', use_last_error=True)
    if u.GetSystemMetrics(80) > 1:  # SM_CMONITORS
        raise OSError('Multiple monitors active, preserving the existing display layout.')
    u.EnumDisplaySettingsW.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(DEVMODE)]
    u.EnumDisplaySettingsW.restype = w.BOOL
    u.ChangeDisplaySettingsW.argtypes = [c.POINTER(DEVMODE), w.DWORD]
    u.ChangeDisplaySettingsW.restype = w.LONG

    def read(index):
        mode = DEVMODE()
        mode.dmSize = c.sizeof(DEVMODE)
        return mode if u.EnumDisplaySettingsW(None, index, c.byref(mode)) else None

    current = read(0xffffffff)
    if current and [current.dmPelsWidth, current.dmPelsHeight] == resolution:
        return
    modes = []
    for index in range(4096):
        mode = read(index)
        if mode is None:
            break
        modes.append(mode)
    target = choose_mode(modes, resolution)
    if target is None:
        raise OSError(f'Requested display resolution {resolution} unavailable.')
    result = u.ChangeDisplaySettingsW(c.byref(target), 2)  # CDS_TEST
    if result != 0:
        raise OSError(f'Display mode test failed: {result}')
    result = u.ChangeDisplaySettingsW(c.byref(target), 0)  # Session only, no registry write
    if result != 0:
        raise OSError(f'Display mode change failed: {result}')
    time.sleep(2)
    current = read(0xffffffff)
    if not current or [current.dmPelsWidth, current.dmPelsHeight] != resolution:
        raise OSError('Display resolution could not be verified.')


def engine_environment(backend, base=None):
    env = dict(os.environ if base is None else base)
    if backend == 'software':
        env['QT_QUICK_BACKEND'] = 'software'
    return env


def engine_running():
    check = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        "if (Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue | Where-Object SessionId -eq (Get-Process -Id $PID).SessionId) { exit 0 }; exit 1"],
        creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=15)
    if check.returncode not in (0, 1):
        raise OSError('Could not inspect Engine DJ process.')
    return check.returncode == 0


def maximize_engine_window(log):
    script = Path(__file__).parent / 'windows' / 'MaximizeEngineWindow.ps1'
    result = subprocess.run(['powershell.exe', '-NoProfile', '-STA', '-NonInteractive',
                             '-ExecutionPolicy', 'Bypass', '-File', str(script)],
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                            capture_output=True, timeout=40)
    detail = (result.stdout + result.stderr).decode('utf-8', 'replace').strip()
    if result.returncode:
        raise OSError(detail or 'Engine DJ window setup failed.')
    log.info('%s', detail)


def prepare_engine(config, log):
    if config.display_resolution is not None:
        try:
            set_resolution(config.display_resolution)
            log.info('Display resolution verified: %s x %s', *config.display_resolution)
        except (OSError, AttributeError) as error:
            log.warning('Display setup failed; continuing with current mode: %s', error)
    if not config.engine_executable:
        return
    try:
        exe = Path(config.engine_executable)
        if not exe.is_file():
            raise OSError(f'Engine DJ executable not found: {exe}')
        if engine_running():
            log.info('Engine DJ already running; render backend applies at its next launch.')
        else:
            subprocess.Popen([str(exe)], cwd=str(exe.parent), env=engine_environment(config.engine_render_backend))
            log.info('Engine DJ launch requested (backend: %s).', config.engine_render_backend)
        maximize_engine_window(log)
    except (OSError, subprocess.SubprocessError) as error:
        log.warning('Optional Engine DJ startup failed: %s', error)
