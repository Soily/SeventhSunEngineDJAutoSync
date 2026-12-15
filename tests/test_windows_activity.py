import ctypes as C
from pathlib import Path

import pytest

from engine_dj_auto_sync import windows_activity as activity, windows_desktop as desktop


@pytest.mark.parametrize('kind, injected', [('keyboard', 0x10), ('mouse', 1)])
def test_own_input_does_not_reset_idle_but_external_input_does(kind, injected):
    now = [0.0]
    clock = activity.ActivityClock(lambda: now[0])
    clock.started()
    for i in range(1, 21):
        now[0] = i / 2
        clock.observed(kind, injected, activity.AUTOSYNC_INPUT_TAG)
        clock.pulse()
    assert clock.snapshot() == (10.0, 'observer startup')
    clock.observed(kind, injected, 0)  # unrelated program / remote injected input
    assert clock.snapshot() == (0.0, kind + ' (external injected input)')
    now[0] = 11.0
    clock.pulse()
    clock.observed(kind, 0, activity.AUTOSYNC_INPUT_TAG)  # marker alone is insufficient
    assert clock.snapshot() == (0.0, kind + ' (external input)')


def test_resume_after_observer_gap_restarts_history():
    now = [0.0]
    clock = activity.ActivityClock(lambda: now[0])
    clock.started()
    now[0] = activity.HEARTBEAT_TIMEOUT + .1
    with pytest.raises(RuntimeError, match='unavailable'):
        clock.snapshot()
    clock.pulse()
    assert clock.snapshot() == (0.0, 'observer resumed')
    clock.invalidate()
    with pytest.raises(RuntimeError, match='unavailable'):
        clock.snapshot()


def test_desktop_reports_actual_activity_separately_from_startup(monkeypatch):
    monkeypatch.setattr(desktop, '_interactive_desktop_reason', lambda: None)
    monkeypatch.setattr(activity, 'activity_snapshot', lambda: (1.25, 'observer startup'))
    assert 'establishing idle history' in desktop.desktop_block_reason(5)
    monkeypatch.setattr(activity, 'activity_snapshot', lambda: (1.25, 'mouse (external input)'))
    assert 'mouse (external input); idle 1.250s' in desktop.desktop_block_reason(5)
    monkeypatch.setattr(activity, 'activity_snapshot', lambda: (5.0, 'mouse (external input)'))
    assert desktop.desktop_block_reason(5) is None


def test_desktop_unavailable_invalidates_history(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop, '_interactive_desktop_reason', lambda: 'locked')
    monkeypatch.setattr(activity, 'invalidate_activity', lambda: calls.append(True))
    assert desktop.desktop_block_reason(5) == 'locked'
    assert calls == [True]


def test_native_hook_layout_uses_pointer_sized_extra_info():
    assert activity._Keyboard.extra.offset == 16
    assert activity._Mouse.extra.offset == (24 if C.sizeof(C.c_void_p) == 8 else 20)
    assert C.sizeof(activity._Keyboard) == (24 if C.sizeof(C.c_void_p) == 8 else 20)
    assert C.sizeof(activity._Mouse) == (32 if C.sizeof(C.c_void_p) == 8 else 24)


def test_native_workers_share_marker_and_do_not_use_unmarked_input_apis():
    native = Path(__file__).resolve().parents[1] / 'src/engine_dj_auto_sync/windows'
    cs = (native / 'AutoDrop.cs').read_text(encoding='utf-8')
    assert f'0x{activity.AUTOSYNC_INPUT_TAG:X}u' in cs
    assert 'Extra=InputTag' in cs and 'SendInput(' in cs
    for path in [*native.glob('*.ps1'), native / 'AutoDrop.cs']:
        source = path.read_text(encoding='utf-8-sig')
        for old in ('SendKeys.SendWait', 'SendKeys]::SendWait', 'mouse_event(', 'keybd_event(', 'SetCursorPos('):
            assert old not in source, (path, old)


def test_guard_does_not_bypass_external_activity_at_commit(monkeypatch):
    import logging
    import sys
    from types import SimpleNamespace
    from engine_dj_auto_sync import removal

    checks = []
    def validate(batch, row, *, check_idle=True):
        checks.append(check_idle)
        if check_idle and not batch.can_submit():
            raise ValueError('External input before commit.')
    monkeypatch.setattr(removal, 'validate_cleanup', validate)
    stub = '''
import sys, time
from pathlib import Path
request = Path(sys.argv[-1]) / 'menu'
request.touch()
approved = request.with_suffix('.ok')
denied = request.with_suffix('.stop')
while not (approved.is_dir() or denied.is_dir()): time.sleep(.01)
sys.exit(0 if approved.is_dir() and not denied.is_dir() else 10)
'''
    result = removal.guarded_cleanup([sys.executable, '-c', stub],
        SimpleNamespace(log=logging.getLogger('guard-test'), can_submit=lambda: False), {}, 0)
    assert checks == [True]
    assert result.returncode == 10


def test_native_input_uses_current_state_and_complete_click_batches():
    native = Path(__file__).resolve().parents[1] / 'src/engine_dj_auto_sync/windows/AutoDrop.cs'
    cs = native.read_text(encoding='utf-8')
    assert 'GetAsyncKeyState(key) & 0x8000' in cs
    # The message-queue state may be stale in a native worker without a pump.
    code = '\n'.join(line for line in cs.splitlines() if not line.lstrip().startswith('//'))
    assert 'Control.MouseButtons' not in code and 'Control.ModifierKeys' not in code
    assert 'Send(MouseInput(right ? 8u : 2u,0,0,0), MouseInput(right ? 16u : 4u,0,0,0));' in code
    assert 'ClickMouse(right);' in code
    assert 'while (IsDown(right ? 2 : 1))' in code
    # Dragging must still hold the button until the actual drag completes.
    assert 'finally { Mouse(4); }' in code
