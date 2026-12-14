"""Synthetic desktop input with a separate Quartz event source."""

import ctypes as c
from contextlib import contextmanager


PRIVATE_STATE = -1
SESSION_EVENT_TAP = 1
COMMAND_FLAG = 1 << 20
# Stable application marker shared with the separately launched drag worker.
# This is a provenance hint, not an authentication or security token.
AUTOSYNC_EVENT_TAG = 0x5353534155544F53
EVENT_SOURCE_USER_DATA = 42


def mark_event(api, event):
    set_field = bind(api, "CGEventSetIntegerValueField", None,
                     c.c_void_p, c.c_uint32, c.c_int64)
    set_field(event, EVENT_SOURCE_USER_DATA, AUTOSYNC_EVENT_TAG)


def bind(api, name, result, *args):
    fn = getattr(api, name)
    fn.restype = result
    fn.argtypes = args
    return fn


@contextmanager
def private_source(api):
    ptr = c.c_void_p
    create = bind(api, "CGEventSourceCreate", ptr, c.c_int32)
    release = bind(api, "CFRelease", None, ptr)
    source = create(PRIVATE_STATE)

    if not source:
        raise RuntimeError("Cannot create private Quartz event source.")

    try:
        yield source
    finally:
        release(source)


def post_event(api, event, flags=0, *, tap=SESSION_EVENT_TAP):
    if not event:
        raise RuntimeError("Cannot create synthetic input event.")

    ptr = c.c_void_p
    release = bind(api, "CFRelease", None, ptr)

    try:
        set_flags = bind(api, "CGEventSetFlags", None, ptr, c.c_uint64)
        post = bind(api, "CGEventPost", None, c.c_uint32, ptr)
        if flags is not None:
            set_flags(event, flags)
        mark_event(api, event)
        post(tap, event)
    finally:
        release(event)


def keypress(keycode, *, command=False):
    api = c.CDLL(
        "/System/Library/Frameworks/"
        "ApplicationServices.framework/ApplicationServices"
    )

    ptr = c.c_void_p
    create = bind(
        api, "CGEventCreateKeyboardEvent",
        ptr, ptr, c.c_uint16, c.c_bool
    )

    flags = COMMAND_FLAG if command else 0

    with private_source(api) as source:
        for down in (True, False):
            event = create(source, keycode, down)
            post_event(api, event, flags)


def type_text(text):
    """Unicode input without keyboard-layout assumptions or clipboard changes."""
    api = c.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
    ptr = c.c_void_p
    create = bind(api,'CGEventCreateKeyboardEvent',ptr,ptr,c.c_uint16,c.c_bool)
    set_text = bind(api,'CGEventKeyboardSetUnicodeString',None,ptr,c.c_size_t,c.POINTER(c.c_uint16))
    with private_source(api) as source:
        for char in text:
            raw = char.encode('utf-16-le')
            units = (c.c_uint16*(len(raw)//2)).from_buffer_copy(raw)
            for down in (True,False):
                event = create(source,0,down)
                if not event:
                    raise RuntimeError('Cannot create Unicode input event.')
                set_text(event,len(units),units)
                post_event(api,event)
