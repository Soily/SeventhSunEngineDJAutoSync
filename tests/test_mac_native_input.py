from unittest.mock import Mock, call
from types import SimpleNamespace

import pytest

from engine_dj_auto_sync.macos import native_input
from engine_dj_auto_sync.macos import folder_removal


def test_private_event_source():
    api = Mock()
    api.CGEventSourceCreate.return_value = 123

    with native_input.private_source(api) as source:
        assert source == 123

    api.CGEventSourceCreate.assert_called_once_with(-1)
    api.CFRelease.assert_called_once_with(123)


def test_failed_private_source():
    api = Mock()
    api.CGEventSourceCreate.return_value = None

    with pytest.raises(RuntimeError):
        with native_input.private_source(api):
            pytest.fail("Invalid source must not be used.")


def test_session_event_post():
    api = Mock()

    native_input.post_event(api, 456)

    api.CGEventSetFlags.assert_called_once_with(456, 0)
    api.CGEventSetIntegerValueField.assert_called_once_with(
        456, native_input.EVENT_SOURCE_USER_DATA, native_input.AUTOSYNC_EVENT_TAG)
    api.CGEventPost.assert_called_once_with(1, 456)
    api.CFRelease.assert_called_once_with(456)


def test_command_a_uses_private_source(monkeypatch):
    api = Mock()
    api.CGEventSourceCreate.return_value = 123
    api.CGEventCreateKeyboardEvent.side_effect = [456, 789]

    monkeypatch.setattr(native_input.c, "CDLL", lambda _: api)

    native_input.keypress(0, command=True)

    assert api.CGEventCreateKeyboardEvent.call_args_list == [
        call(123, 0, True),
        call(123, 0, False),
    ]

    assert api.CGEventSetFlags.call_args_list == [
        call(456, 1 << 20),
        call(789, 1 << 20),
    ]

    assert api.CGEventPost.call_args_list == [
        call(1, 456),
        call(1, 789),
    ]

    assert api.CFRelease.call_args_list == [
        call(456), call(789), call(123)
    ]


def test_folder_selection_uses_private_keyboard_input(monkeypatch):
    screen = SimpleNamespace(bounds=(1, 0, 30, 1920, 960))
    keyboard = Mock()
    script = Mock()

    monkeypatch.setattr(folder_removal, "window", lambda: screen.bounds)
    monkeypatch.setattr(folder_removal, "keypress", keyboard)
    monkeypatch.setattr(folder_removal.subprocess, "run", script)
    monkeypatch.setattr(folder_removal.time, "sleep", lambda _: None)

    folder_removal.select_all(screen)

    keyboard.assert_called_once_with(0, command=True)
    assert "frontmost" in script.call_args.args[0][-1]
    assert "keystroke" not in script.call_args.args[0][-1]


def test_drag_event_keeps_hid_tap_and_modifiers_but_carries_same_tag():
    api = Mock()
    native_input.post_event(api, 456, flags=None, tap=0)
    api.CGEventSetFlags.assert_not_called()
    api.CGEventSetIntegerValueField.assert_called_once_with(
        456, native_input.EVENT_SOURCE_USER_DATA, native_input.AUTOSYNC_EVENT_TAG)
    api.CGEventPost.assert_called_once_with(0, 456)
    assert api.mock_calls.index(call.CGEventSetIntegerValueField(
        456, native_input.EVENT_SOURCE_USER_DATA, native_input.AUTOSYNC_EVENT_TAG)) < api.mock_calls.index(call.CGEventPost(0, 456))
    api.CFRelease.assert_called_once_with(456)


def test_menu_dismissal_uses_tagged_escape(monkeypatch):
    from engine_dj_auto_sync.macos import removal
    keyboard = Mock()
    monkeypatch.setattr(native_input, 'keypress', keyboard)
    monkeypatch.setattr(removal.time, 'sleep', lambda _: None)
    bounds = (1, 0, 30, 1920, 960)
    screen = SimpleNamespace(bounds=bounds, menu_active=True, verify=Mock())
    monkeypatch.setattr(removal, 'window', lambda: bounds)
    removal.Screen.close_menu(screen, 'menu')
    keyboard.assert_called_once_with(53)
    assert screen.menu_active is False
    screen.verify.assert_called_once_with('menu')

    monkeypatch.setattr(removal, 'window', lambda: (2, *bounds[1:]))
    with pytest.raises(ValueError, match='window changed'):
        removal.Screen.close_menu(screen, 'menu')
    keyboard.assert_called_once_with(53)
