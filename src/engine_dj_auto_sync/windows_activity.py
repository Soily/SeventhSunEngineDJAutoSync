"""Passive Win32 session input observer; retains timing, never key contents.

Every native AutoSync input uses the same dwExtraInfo marker. Only tagged,
actually injected events are ignored, including events from child workers.
All other inputs, including remote and other software inputs, count as external.
"""
import ctypes as C
import threading
import time

AUTOSYNC_INPUT_TAG = 0x53534153
HEARTBEAT_TIMEOUT = 2.0


class ActivityClock:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.lock = threading.Lock()
        self.last_external = None
        self.last_pulse = None
        self.last_kind = 'observer startup'
        self.own_events = 0
        self.external_events = 0

    def started(self):
        with self.lock:
            self.last_external = self.last_pulse = self.now()
            self.last_kind = 'observer startup'

    def observed(self, kind, flags, tag):
        injected = flags & (0x10 if kind == 'keyboard' else 0x01)
        with self.lock:
            if injected and tag == AUTOSYNC_INPUT_TAG:
                self.own_events += 1
                return
            self.external_events += 1
            self.last_external = self.now()
            self.last_kind = kind + (' (external injected input)' if injected else ' (external input)')

    def pulse(self):
        with self.lock:
            now = self.now()
            if self.last_pulse is None or now - self.last_pulse > HEARTBEAT_TIMEOUT:
                self.last_external = now
                self.last_kind = 'observer resumed'
            self.last_pulse = now

    def invalidate(self):
        with self.lock:
            self.last_pulse = None

    def snapshot(self):
        with self.lock:
            now = self.now()
            if self.last_pulse is None or self.last_external is None or now - self.last_pulse > HEARTBEAT_TIMEOUT:
                raise RuntimeError('Windows input activity observer unavailable; will recheck.')
            return max(0.0, now - self.last_external), self.last_kind


class _Point(C.Structure):
    _fields_ = [('x', C.c_int32), ('y', C.c_int32)]


class _Keyboard(C.Structure):
    _fields_ = [('key', C.c_uint32), ('scan', C.c_uint32), ('flags', C.c_uint32),
                ('time', C.c_uint32), ('extra', C.c_size_t)]


class _Mouse(C.Structure):
    _fields_ = [('point', _Point), ('data', C.c_uint32), ('flags', C.c_uint32),
                ('time', C.c_uint32), ('extra', C.c_size_t)]


class _Message(C.Structure):
    _fields_ = [('hwnd', C.c_void_p), ('message', C.c_uint32), ('wparam', C.c_size_t),
                ('lparam', C.c_ssize_t), ('time', C.c_uint32), ('point', _Point),
                ('private', C.c_uint32)]


class WindowsActivityMonitor:
    """Low-level hooks on a dedicated message-pump thread in the local session."""
    def __init__(self):
        self.clock = ActivityClock()
        self.ready = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._run, name='AutoSync Windows input observer', daemon=True)
        self.thread.start()

    def snapshot(self):
        if not self.ready.wait(HEARTBEAT_TIMEOUT):
            raise RuntimeError('Windows input activity observer starting; will recheck.')
        if self.error is not None:
            raise RuntimeError(self.error)
        return self.clock.snapshot()

    def _run(self):
        handles = []
        unhook = None
        try:
            u = C.WinDLL('user32', use_last_error=True)
            k = C.WinDLL('kernel32', use_last_error=True)
            callback_type = C.WINFUNCTYPE(C.c_ssize_t, C.c_int, C.c_size_t, C.c_ssize_t)
            hook = u.SetWindowsHookExW
            hook.argtypes = [C.c_int, callback_type, C.c_void_p, C.c_uint32]
            hook.restype = C.c_void_p
            unhook = u.UnhookWindowsHookEx
            unhook.argtypes = [C.c_void_p]
            unhook.restype = C.c_int
            next_hook = u.CallNextHookEx
            next_hook.argtypes = [C.c_void_p, C.c_int, C.c_size_t, C.c_ssize_t]
            next_hook.restype = C.c_ssize_t
            module = k.GetModuleHandleW
            module.argtypes = [C.c_wchar_p]
            module.restype = C.c_void_p
            peek = u.PeekMessageW
            peek.argtypes = [C.POINTER(_Message), C.c_void_p, C.c_uint32, C.c_uint32, C.c_uint32]
            peek.restype = C.c_int
            dispatch = u.DispatchMessageW
            dispatch.argtypes = [C.POINTER(_Message)]
            dispatch.restype = C.c_ssize_t
            msg = _Message()
            # Create the thread message queue before installing global hooks.
            peek(C.byref(msg), None, 0, 0, 0)

            def callback(kind, structure):
                @callback_type
                def observe(code, wparam, lparam):
                    if code == 0:
                        try:
                            data = C.cast(lparam, C.POINTER(structure)).contents
                            self.clock.observed(kind, data.flags, data.extra)
                        except Exception:
                            self.clock.invalidate()
                            self.error = 'Windows input activity observation failed.'
                    return next_hook(None, code, wparam, lparam)
                return observe

            # Retain callback objects for the entire lifetime of their hooks.
            callbacks = (callback('keyboard', _Keyboard), callback('mouse', _Mouse))
            for kind, observer in zip((13, 14), callbacks):
                handle = hook(kind, observer, module(None), 0)
                if not handle:
                    raise C.WinError(C.get_last_error())
                handles.append(handle)
            self.clock.started()
            self.ready.set()
            while self.error is None:
                while peek(C.byref(msg), None, 0, 0, 1):
                    if msg.message == 0x12:  # WM_QUIT
                        return
                    dispatch(C.byref(msg))
                self.clock.pulse()
                time.sleep(.015)
        except Exception as exc:
            self.error = 'Windows input activity observer failed: ' + str(exc)
        finally:
            self.clock.invalidate()
            self.ready.set()
            if unhook is not None:
                for handle in handles:
                    unhook(handle)


_monitor = None
_monitor_lock = threading.Lock()


def activity_snapshot():
    global _monitor
    with _monitor_lock:
        if _monitor is None or not _monitor.thread.is_alive():
            _monitor = WindowsActivityMonitor()
        observer = _monitor
    return observer.snapshot()


def invalidate_activity():
    with _monitor_lock:
        if _monitor is not None:
            _monitor.clock.invalidate()
