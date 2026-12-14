"""Deterministic tests for the activity clock and observer failure behaviour."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from engine_dj_auto_sync.macos import activity, backend
from engine_dj_auto_sync.macos.native_input import AUTOSYNC_EVENT_TAG


@pytest.fixture
def clock():
    now = [100.0]
    clock = activity.ActivityClock(now=lambda: now[0])
    clock.started()
    def advance(seconds):
        # Simulate the observer's regular run-loop heartbeat during idle.
        while seconds > 0:
            step = min(seconds, .25)
            now[0] += step
            seconds -= step
            clock.pulse()
    return clock, advance, now


def test_own_clicks_and_drag_do_not_reset_external_idle(clock):
    clock, advance, _ = clock
    advance(6)
    for _ in range(3):
        clock.observed(AUTOSYNC_EVENT_TAG)
        advance(1)
    assert clock.elapsed() == 9


@pytest.mark.parametrize('external_tag', [0, 123, -1])
def test_external_activity_resets_idle(clock, external_tag):
    clock, advance, _ = clock
    advance(8)
    clock.observed(external_tag)
    advance(.5)
    assert clock.elapsed() == .5


def test_monitor_unavailable_is_not_idle(clock):
    clock, advance, now = clock
    advance(7)
    now[0] += activity.HEARTBEAT_TIMEOUT + .1
    with pytest.raises(RuntimeError, match='observer unavailable'):
        clock.elapsed()
    clock.pulse()
    assert clock.elapsed() == 0  # a resumed observer cannot reuse stale idle time
    clock.unavailable()
    clock.pulse()
    with pytest.raises(RuntimeError, match='observer unavailable'):
        clock.elapsed()
    clock.started()
    assert clock.elapsed() == 0


def test_backend_permission_and_observer_failure_defer_native_changes(monkeypatch):
    monkeypatch.delenv('SSH_CONNECTION', raising=False)
    monkeypatch.delenv('SSH_TTY', raising=False)
    api = SimpleNamespace(AXIsProcessTrusted=lambda: True,
                          CGPreflightScreenCaptureAccess=lambda: True,
                          CGPreflightListenEventAccess=lambda: False)
    monkeypatch.setattr(backend, '_desktop', lambda: api)
    read = Mock(side_effect=RuntimeError('observer unavailable'))
    monkeypatch.setattr(backend, 'activity_idle_seconds', read)
    assert 'Input Monitoring' in backend.desktop_block_reason(5)
    read.assert_not_called()
    api.CGPreflightListenEventAccess = lambda: True
    assert 'observer unavailable' in backend.desktop_block_reason(0)
    read.return_value = 10
    read.side_effect = None
    assert backend.desktop_block_reason(5) is None


def test_monitor_restarts_after_thread_stops(monkeypatch):
    old = SimpleNamespace(thread=SimpleNamespace(is_alive=lambda: False))
    new = SimpleNamespace(thread=SimpleNamespace(is_alive=lambda: True), elapsed=lambda: 7)
    create = Mock(return_value=new)
    monkeypatch.setattr(activity, '_monitor', old)
    monkeypatch.setattr(activity, 'QuartzActivityMonitor', create)
    assert activity.activity_idle_seconds() == 7
    assert activity.activity_idle_seconds() == 7
    create.assert_called_once_with()


def test_input_mask_includes_keys_buttons_motion_drags_and_scroll():
    assert all(activity.INPUT_MASK & (1 << kind) for kind in
               (1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 22, 25, 26, 27))


def test_secure_keyboard_input_cannot_be_reported_as_idle():
    observer = activity.QuartzActivityMonitor.__new__(activity.QuartzActivityMonitor)
    observer.ready = Mock()
    observer.ready.wait.return_value = True
    observer.error = None
    observer.secure_input = lambda: True
    observer.clock = Mock()
    with pytest.raises(RuntimeError, match='Secure Input'):
        observer.elapsed()
    observer.clock.elapsed.assert_not_called()


def test_authorization_passes_input_monitoring_request_to_existing_dialog(monkeypatch):
    from engine_dj_auto_sync.macos import permissions
    ax, cg = Mock(), Mock()
    monkeypatch.setattr(permissions.ctypes, 'CDLL', lambda path: ax if 'ApplicationServices' in path else cg)
    dialog = Mock(return_value=True)
    monkeypatch.setattr(permissions, 'permission_dialog', dialog)
    reopen = Mock()
    assert permissions.authorize(reopen)
    steps, screen_request, restart = dialog.call_args.args
    assert steps[-1][:2] == (cg.CGPreflightListenEventAccess, 'ListenEvent')
    assert screen_request is cg.CGRequestScreenCaptureAccess
    assert restart is reopen
    assert dialog.call_args.kwargs['request_input'] is cg.CGRequestListenEventAccess
    cg.CGRequestListenEventAccess.assert_not_called()
    cg.CGRequestScreenCaptureAccess.assert_not_called()
