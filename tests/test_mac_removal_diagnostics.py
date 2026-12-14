"""Diagnostics distinguish rejected operations without authorizing new clicks."""
from contextlib import nullcontext
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.macos import backend, removal
from engine_dj_auto_sync.sync_service import SyncService


def test_changed_pixel_bounds_and_count():
    before = bytes(4 * 6 * 4)
    after = bytearray(before)
    for x, y in ((1, 1), (4, 2), (2, 3)):
        after[(y * 6 + x) * 4] = 100
    assert removal.frame_delta(before, after, 6, 4) == (3, (1, 1, 4, 3))
    assert removal.frame_delta(before, before, 6, 4) == (0, None)
    with pytest.raises(ValueError, match='Incompatible'):
        removal.frame_delta(before, after[:-1], 6, 4)


def test_verification_distinguishes_geometry_from_pixels(monkeypatch, tmp_path):
    screen = removal.Screen.__new__(removal.Screen)
    screen.bounds = (42, 0, 30, 1920, 960)
    region = (10, 300, 265, 580)
    view = (region, 'original')
    raw = tmp_path / 'original.png'
    raw.write_bytes(b'original frame')
    screen.remember_frame(view, raw)
    capture = Mock(return_value='original')
    monkeypatch.setattr(removal, 'capture', capture)
    monkeypatch.setattr(removal, 'window', lambda: (43, 0, 30, 1920, 960))
    with pytest.raises(ValueError, match='window identity or geometry'):
        screen.verify(view)
    capture.assert_not_called()
    monkeypatch.setattr(removal, 'window', lambda: screen.bounds)
    screen.verify(view)
    capture.return_value = 'changed'
    describe = Mock(return_value='changed_pixels=2/100, pixel_bounds=(3, 5, 2, 1)')
    monkeypatch.setattr(removal, 'describe_frame_delta', describe)
    with pytest.raises(ValueError, match='capture checksum mismatch.*changed_pixels=2/100'):
        screen.verify(view)
    assert describe.call_args.args[0] == b'original frame'
    describe.side_effect = RuntimeError('diagnostic unavailable')
    with pytest.raises(ValueError, match='capture checksum mismatch.*pixel diagnostic unavailable'):
        screen.verify(view)


@pytest.mark.parametrize('case, expected', [
    ('detect_moves', 'move detection disabled'),
    ('remove_missing', 'managed removal disabled'),
    ('session', 'automatic session cannot submit'),
    ('root', 'configured playlist root changed'),
    ('uuid', 'primary database identity changed'),
    ('plan', "changed fields=.*playlist_id"),
    ('missing_plan', 'plan unavailable: No verified replacement'),
])
def test_move_verification_reports_exact_rejection(monkeypatch, case, expected):
    plan = {'playlist_id': 2}
    row = dict(move_target=plan, root_id=1, primary_uuid='db', database_uuid='db')
    hierarchy = SimpleNamespace(root=1, primary=SimpleNamespace(uuid='db'))
    cfg = SimpleNamespace(detect_moves=True, remove_missing=True)
    batch = SimpleNamespace(cfg=cfg, hierarchy=lambda: hierarchy, can_submit=lambda: True)
    current_plan = dict(plan)
    if case in ('detect_moves', 'remove_missing'):
        setattr(cfg, case, False)
    elif case == 'session':
        batch.can_submit = lambda: False
    elif case == 'root':
        hierarchy.root = 3
    elif case == 'uuid':
        hierarchy.primary.uuid = 'different'
    elif case == 'plan':
        current_plan['playlist_id'] = 5
    elif case == 'missing_plan':
        current_plan = 'No verified replacement'
    monkeypatch.setattr(removal, 'move_plan', lambda *_: current_plan)
    with pytest.raises(ValueError, match=expected):
        removal.verified_playlist(batch, row)


@pytest.mark.parametrize('case, reason', [
    ('stop', 'Service stopping'),
    ('disabled', 'Automatic import disabled'),
    ('mode', 'Current mode: performance'),
    ('idle', 'Recent input'),
])
def test_submission_logs_actual_block_reason(tmp_path, caplog, case, reason):
    cfg = AppConfig(startup_mode='automatic', auto_import=True)
    service = SyncService(cfg, tmp_path/'lib.db', logging.getLogger('test-submit'),
                          monitor=Mock(), ready=lambda: True)
    if case == 'stop':
        service.stop_event.set()
    elif case == 'disabled':
        cfg.auto_import = False
    elif case == 'mode':
        service.runtime.set_mode('performance')
    else:
        service.block_reason = lambda: 'Recent input'
    with caplog.at_level(logging.INFO):
        assert not service.can_submit()
    assert 'Submission deferred: ' + reason in caplog.text


def test_idle_diagnostic_records_measurement(monkeypatch):
    monkeypatch.delenv('SSH_CONNECTION', raising=False)
    monkeypatch.delenv('SSH_TTY', raising=False)
    api = SimpleNamespace(AXIsProcessTrusted=lambda: True,
                          CGPreflightScreenCaptureAccess=lambda: True,
                          CGPreflightListenEventAccess=lambda: True)
    monkeypatch.setattr(backend, '_desktop', lambda: api)
    monkeypatch.setattr(backend, 'activity_idle_seconds', lambda: .125)
    assert 'Idle 0.125s, required 5s.' in backend.desktop_block_reason(5)
    assert backend.desktop_block_reason(0) is None


def test_removal_failure_logs_traceback_without_submitting(monkeypatch, caplog):
    monkeypatch.setattr(removal, 'batch_lock', lambda *_: nullcontext())
    def fail(*_):
        raise ValueError('example identity failure')
    monkeypatch.setattr(removal, 'ensure_identity', fail)
    click = Mock()
    monkeypatch.setattr(removal, 'click', click)
    batch = SimpleNamespace(log=logging.getLogger('test-removal'))
    assert removal.remove(batch, {}) == 'deferred: example identity failure'
    assert batch.removal_preflight_safe and not getattr(batch, 'removal_hold', None)
    click.assert_not_called()
    assert 'Traceback' in caplog.text and 'ensure_identity' in caplog.text


def test_qimage_delta_reports_actual_changed_area(tmp_path):
    qt = pytest.importorskip('PySide6.QtGui')
    a = qt.QImage(8, 6, qt.QImage.Format.Format_RGB32)
    a.fill(qt.QColor('#222222'))
    before = tmp_path / 'before.png'
    assert a.save(str(before))
    b = a.copy()
    b.setPixelColor(2, 1, qt.QColor('#ffffff'))
    b.setPixelColor(5, 3, qt.QColor('#ffffff'))
    after = tmp_path / 'after.png'
    assert b.save(str(after))
    assert removal.describe_frame_delta(before.read_bytes(), after) == (
        'changed_pixels=2/48, pixel_bounds=(2, 1, 4, 3), capture_size=(8, 6)')
