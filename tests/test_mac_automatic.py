from types import SimpleNamespace
import pytest
from engine_dj_auto_sync.macos import backend, vision


def test_mac_desktop_checks(monkeypatch):
    for name in ('SSH_CONNECTION', 'SSH_TTY'):
        monkeypatch.delenv(name, raising=False)
    api = SimpleNamespace(AXIsProcessTrusted=lambda: True, CGPreflightScreenCaptureAccess=lambda: True,
                          CGEventSourceSecondsSinceLastEventType=lambda *_: 2)
    monkeypatch.setattr(backend, '_desktop', lambda: api)
    assert backend.desktop_block_reason(1) is None
    assert 'Recent' in backend.desktop_block_reason(5)
    api.AXIsProcessTrusted = lambda: False
    assert 'Accessibility' in backend.desktop_block_reason(1)
    monkeypatch.setenv('SSH_TTY', 'remote')
    assert 'Terminal' in backend.desktop_block_reason(1)


def test_mac_worker_rechecks_sidebar(monkeypatch):
    monkeypatch.setattr(vision, 'window', lambda: (42, 0, 30, 1920, 960))
    monkeypatch.setattr(vision, 'capture', lambda *_: 'new')
    region = (0, 300, 265, 580)
    vision.check_target(42, region, 'new')
    for pid, digest in [(41, 'new'), (42, 'old')]:
        with pytest.raises(ValueError):
            vision.check_target(pid, region, digest)


def test_mac_vision_capture(tmp_path, monkeypatch):
    from PySide6.QtGui import QImage
    def screenshot(cmd, **kwargs):
        image = QImage(265, 580, QImage.Format.Format_RGB32)
        image.fill(0xff123456)
        assert image.save(str(cmd[-1]))
    monkeypatch.setattr(vision.subprocess, 'run', screenshot)
    region = (0, 300, 265, 580)
    assert vision.capture(region, tmp_path/'a.png') == vision.capture(region, tmp_path/'b.png')
    rows = [dict(text='• Collection', y=.11),
            dict(text='• AutoSync Test', x=.45, y=.233, confidence=1)]
    assert vision.locate(rows, 'AutoSync Test', region) == (119, 435)
    with pytest.raises(ValueError):
        vision.locate(rows + [rows[-1]], 'AutoSync Test', region)
