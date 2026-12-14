"""Passive session input observer. Only the time of external activity is retained.

Quartz global idle counters include our own synthetic events. All AutoSync
mouse and keyboard events (including the separate drag process) carry a tag;
untagged events are conservatively treated as external activity.
"""
import ctypes as c
import logging
import threading
import time

from .native_input import (AUTOSYNC_EVENT_TAG, EVENT_SOURCE_USER_DATA,
                           SESSION_EVENT_TAP, bind)


# Mouse buttons, motion, drags, keys, modifiers, scroll and tablet activity.
INPUT_TYPES = frozenset((1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 22, 23, 24, 25, 26, 27))
INPUT_MASK = sum(1 << kind for kind in INPUT_TYPES)
TAP_DISABLED = frozenset((0xfffffffe, 0xffffffff))
RUN_LOOP_SLICE = .25
# A missing run-loop heartbeat is an unavailable observer, not an idle user.
HEARTBEAT_TIMEOUT = 2.0


class ActivityClock:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.lock = threading.Lock()
        self.last_external = None
        self.last_pulse = None

    def started(self):
        with self.lock:
            self.last_external = self.last_pulse = self.now()

    def observed(self, tag):
        if tag != AUTOSYNC_EVENT_TAG:
            with self.lock:
                self.last_external = self.now()

    def pulse(self):
        with self.lock:
            if self.last_pulse is not None:
                now = self.now()
                if now - self.last_pulse > HEARTBEAT_TIMEOUT:
                    # Resume after a stalled run loop or system sleep: coverage
                    # during the gap is unknown, so restart the idle interval.
                    self.last_external = now
                self.last_pulse = now

    def unavailable(self):
        with self.lock:
            self.last_pulse = None

    def elapsed(self):
        with self.lock:
            now = self.now()
            if (self.last_pulse is None or self.last_external is None
                    or now - self.last_pulse > HEARTBEAT_TIMEOUT):
                raise RuntimeError('macOS input activity observer unavailable; will recheck.')
            return max(0.0, now - self.last_external)


class QuartzActivityMonitor:
    """One read-only event tap on a dedicated CFRunLoop, per application process."""
    def __init__(self):
        self.clock = ActivityClock()
        self.ready = threading.Event()
        self.error = None
        self.secure_input = None
        self.thread = threading.Thread(target=self._run, name='AutoSync input observer', daemon=True)
        self.thread.start()

    def elapsed(self):
        if not self.ready.wait(HEARTBEAT_TIMEOUT):
            raise RuntimeError('macOS input activity observer starting; will recheck.')
        if self.error is not None:
            raise RuntimeError(self.error)
        if self.secure_input is not None and self.secure_input():
            raise RuntimeError('macOS Secure Input is active; keyboard activity cannot be observed.')
        return self.clock.elapsed()

    def _run(self):
        ptr = c.c_void_p
        callback_type = c.CFUNCTYPE(ptr, ptr, c.c_uint32, ptr, ptr)
        tap = source = loop = None
        fault = None
        try:
            cg = c.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
            cf = c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
            carbon = c.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon')
            secure_input = bind(carbon, 'IsSecureEventInputEnabled', c.c_bool)
            self.secure_input = secure_input
            listen_allowed = bind(cg, 'CGPreflightListenEventAccess', c.c_bool)
            read_tag = bind(cg, 'CGEventGetIntegerValueField', c.c_int64, ptr, c.c_uint32)
            create = bind(cg, 'CGEventTapCreate', ptr, c.c_uint32, c.c_uint32,
                          c.c_uint32, c.c_uint64, callback_type, ptr)
            enable = bind(cg, 'CGEventTapEnable', None, ptr, c.c_bool)
            enabled = bind(cg, 'CGEventTapIsEnabled', c.c_bool, ptr)
            release = bind(cf, 'CFRelease', None, ptr)
            invalidate = bind(cf, 'CFMachPortInvalidate', None, ptr)
            make_source = bind(cf, 'CFMachPortCreateRunLoopSource', ptr, ptr, ptr, c.c_long)
            get_loop = bind(cf, 'CFRunLoopGetCurrent', ptr)
            add = bind(cf, 'CFRunLoopAddSource', None, ptr, ptr, ptr)
            remove = bind(cf, 'CFRunLoopRemoveSource', None, ptr, ptr, ptr)
            run = bind(cf, 'CFRunLoopRunInMode', c.c_int32, ptr, c.c_double, c.c_bool)
            mode = ptr.in_dll(cf, 'kCFRunLoopDefaultMode')

            @callback_type
            def callback(_proxy, kind, event, _user):
                nonlocal fault
                try:
                    if kind in TAP_DISABLED:
                        # Coverage was interrupted. Do not retain an old idle time.
                        self.clock.unavailable()
                        enable(tap, True)
                        if not enabled(tap):
                            raise RuntimeError('macOS disabled the input activity observer.')
                        if not secure_input():
                            self.clock.started()
                    elif kind in INPUT_TYPES and event:
                        self.clock.observed(read_tag(event, EVENT_SOURCE_USER_DATA))
                except Exception as exc:
                    # Never allow a ctypes callback exception to pass silently.
                    self.clock.unavailable()
                    fault = str(exc)
                return event  # listen-only; never modify, consume or record input

            # Session event tap, head insertion, listen-only. No root access.
            tap = create(SESSION_EVENT_TAP, 0, 1, INPUT_MASK, callback, None)
            if not tap:
                raise RuntimeError('Cannot observe macOS input. Check Input Monitoring permission and reopen AutoSync.')
            source = make_source(None, tap, 0)
            if not source:
                raise RuntimeError('Cannot create macOS input observer run-loop source.')
            loop = get_loop()
            add(loop, source, mode)
            enable(tap, True)
            if not enabled(tap):
                raise RuntimeError('Cannot enable macOS input activity observer.')
            protected = secure_input()
            if not protected:
                self.clock.started()
            self.ready.set()
            logging.getLogger('engine_dj_auto_sync').info('macOS external input observer started (listen-only).')
            while True:
                result = run(mode, RUN_LOOP_SLICE, False)
                if not listen_allowed():
                    raise RuntimeError('macOS Input Monitoring permission was revoked.')
                if fault is not None:
                    raise RuntimeError(fault)
                if result in (1, 2):  # finished or stopped
                    raise RuntimeError('macOS input activity observer run loop stopped.')
                if not enabled(tap):
                    # The callback may not have been delivered after a disable.
                    self.clock.unavailable()
                    enable(tap, True)
                    if not enabled(tap):
                        raise RuntimeError('macOS disabled the input activity observer.')
                    self.clock.started()
                # Secure keyboard entry intentionally hides key events. Never
                # claim idle while the OS prevents observing external input.
                protected_now = secure_input()
                if protected_now:
                    self.clock.unavailable()
                elif protected:
                    self.clock.started()
                protected = protected_now
                self.clock.pulse()
        except Exception as exc:
            self.clock.unavailable()
            self.error = str(exc)
            logging.getLogger('engine_dj_auto_sync').warning('macOS input observer: %s', exc)
        finally:
            self.ready.set()
            if loop and source:
                remove(loop, source, mode)
            if tap:
                invalidate(tap)
            if source:
                release(source)
            if tap:
                release(tap)


_monitor = None
_monitor_lock = threading.Lock()


def activity_idle_seconds():
    """Start on first native check; retry automatically if the observer stops."""
    global _monitor
    with _monitor_lock:
        if _monitor is None or not _monitor.thread.is_alive():
            _monitor = QuartzActivityMonitor()
        monitor = _monitor
    return monitor.elapsed()
