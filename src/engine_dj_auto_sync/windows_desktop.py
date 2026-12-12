"""Read-only Win32 session checks. Never unlock or attach to another session."""
import os
import ctypes as C
from ctypes import wintypes as W


def desktop_ready(minimum_idle_seconds=0):
    if os.name != 'nt':
        return False
    try:
        k, u, wts = (C.WinDLL(n, use_last_error=True) for n in ('kernel32', 'user32', 'wtsapi32'))
        k.ProcessIdToSessionId.argtypes = [W.DWORD, C.POINTER(W.DWORD)]
        k.ProcessIdToSessionId.restype = W.BOOL
        sid = W.DWORD()
        if not k.ProcessIdToSessionId(os.getpid(), C.byref(sid)) or sid.value == 0:
            return False
        wts.WTSQuerySessionInformationW.argtypes = [W.HANDLE,W.DWORD,C.c_int,C.POINTER(C.c_void_p),C.POINTER(W.DWORD)]
        wts.WTSQuerySessionInformationW.restype = W.BOOL
        wts.WTSFreeMemory.argtypes = [C.c_void_p]
        wts.WTSFreeMemory.restype = None
        buf, size = C.c_void_p(), W.DWORD()
        if not wts.WTSQuerySessionInformationW(None,sid,8,C.byref(buf),C.byref(size)):
            return False
        try:
            if not buf or size.value < 4 or C.cast(buf,C.POINTER(C.c_int))[0] != 0:
                return False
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
            return False
        try:
            name, needed = C.create_unicode_buffer(256), W.DWORD()
            if not u.GetUserObjectInformationW(desktop,2,name,C.sizeof(name),C.byref(needed)) or name.value.casefold() != 'default':
                return False
        finally:
            u.CloseDesktop(desktop)
        if minimum_idle_seconds:
            class LASTINPUTINFO(C.Structure):
                _fields_ = [('cbSize', W.UINT), ('dwTime', W.DWORD)]
            info = LASTINPUTINFO(C.sizeof(LASTINPUTINFO),0)
            u.GetLastInputInfo.argtypes = [C.POINTER(LASTINPUTINFO)]
            u.GetLastInputInfo.restype = W.BOOL
            k.GetTickCount.restype = W.DWORD
            if not u.GetLastInputInfo(C.byref(info)):
                return False
            if ((k.GetTickCount() - info.dwTime) & 0xffffffff) < minimum_idle_seconds * 1000:
                return False
        return True
    except (OSError, ValueError, AttributeError):
        return False
