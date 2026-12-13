"""Read-only Win32 session checks. Never unlock or attach to another session."""
import os
import ctypes as C
from ctypes import wintypes as W


def is_lock_screen_process(path):
    # Windows system UI, including LockApp on the Default desktop.
    return path.replace('\\', '/').rsplit('/', 1)[-1].casefold() in ('lockapp.exe', 'logonui.exe')


def foreground_is_lock_screen(k, u):
    u.GetForegroundWindow.restype = W.HWND
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return False
    u.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
    u.GetWindowThreadProcessId.restype = W.DWORD
    pid = W.DWORD()
    u.GetWindowThreadProcessId(hwnd, C.byref(pid))
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenProcess.restype = W.HANDLE
    k.CloseHandle.argtypes = [W.HANDLE]
    k.CloseHandle.restype = W.BOOL
    k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
    k.QueryFullProcessImageNameW.restype = W.BOOL
    handle = k.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return False  # other existing desktop and native window checks still apply
    try:
        name = C.create_unicode_buffer(32768)
        size = W.DWORD(len(name))
        return bool(k.QueryFullProcessImageNameW(handle, 0, name, C.byref(size))) and is_lock_screen_process(name.value)
    finally:
        k.CloseHandle(handle)


def desktop_block_reason(minimum_idle_seconds=0):
    if os.name != 'nt':
        return 'Interactive desktop unavailable.'
    try:
        k, u, wts = (C.WinDLL(n, use_last_error=True) for n in ('kernel32', 'user32', 'wtsapi32'))
        k.ProcessIdToSessionId.argtypes = [W.DWORD, C.POINTER(W.DWORD)]
        k.ProcessIdToSessionId.restype = W.BOOL
        sid = W.DWORD()
        if not k.ProcessIdToSessionId(os.getpid(), C.byref(sid)) or sid.value == 0:
            return 'Interactive desktop unavailable.'
        wts.WTSQuerySessionInformationW.argtypes = [W.HANDLE,W.DWORD,C.c_int,C.POINTER(C.c_void_p),C.POINTER(W.DWORD)]
        wts.WTSQuerySessionInformationW.restype = W.BOOL
        wts.WTSFreeMemory.argtypes = [C.c_void_p]
        wts.WTSFreeMemory.restype = None
        buf, size = C.c_void_p(), W.DWORD()
        if not wts.WTSQuerySessionInformationW(None,sid,8,C.byref(buf),C.byref(size)):
            return 'Interactive desktop unavailable.'
        try:
            if not buf or size.value < 4 or C.cast(buf,C.POINTER(C.c_int))[0] != 0:
                return 'Interactive desktop unavailable.'
        finally:
            wts.WTSFreeMemory(buf)
        u.OpenInputDesktop.argtypes = [W.DWORD,W.BOOL,W.DWORD]
        u.OpenInputDesktop.restype = W.HANDLE
        u.CloseDesktop.argtypes = [W.HANDLE]
        u.CloseDesktop.restype = W.BOOL
        u.GetUserObjectInformationW.argtypes = [W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.POINTER(W.DWORD)]
        u.GetUserObjectInformationW.restype = W.BOOL
        desktop = u.OpenInputDesktop(0,False,1)  # DESKTOP_READOBJECTS
        if not desktop:
            return 'Interactive desktop unavailable.'
        try:
            name, needed = C.create_unicode_buffer(256), W.DWORD()
            if not u.GetUserObjectInformationW(desktop,2,name,C.sizeof(name),C.byref(needed)) or name.value.casefold() != 'default':
                return 'Interactive desktop unavailable.'
        finally:
            u.CloseDesktop(desktop)
        if foreground_is_lock_screen(k, u):
            return 'Windows lock screen is active; unlock the session before importing.'
        if minimum_idle_seconds:
            class LASTINPUTINFO(C.Structure):
                _fields_ = [('cbSize', W.UINT), ('dwTime', W.DWORD)]
            info = LASTINPUTINFO(C.sizeof(LASTINPUTINFO),0)
            u.GetLastInputInfo.argtypes = [C.POINTER(LASTINPUTINFO)]
            u.GetLastInputInfo.restype = W.BOOL
            k.GetTickCount.restype = W.DWORD
            if not u.GetLastInputInfo(C.byref(info)):
                return 'Interactive desktop unavailable.'
            if ((k.GetTickCount() - info.dwTime) & 0xffffffff) < minimum_idle_seconds * 1000:
                return 'Recent keyboard or mouse input; import deferred.'
        return None
    except (OSError, ValueError, AttributeError):
        return 'Interactive desktop unavailable.'


def desktop_ready(minimum_idle_seconds=0):
    return desktop_block_reason(minimum_idle_seconds) is None
