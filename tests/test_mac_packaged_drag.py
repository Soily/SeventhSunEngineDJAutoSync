from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

from engine_dj_auto_sync.macos import backend, drag


@pytest.fixture
def launcher():
    source = Path(__file__).resolve().parents[1] / "packaging/macos/launch.py"
    spec = spec_from_file_location("mac_installer_launcher", source)
    launcher = module_from_spec(spec)
    spec.loader.exec_module(launcher)
    return launcher


def test_packaged_executable_dispatches_drag_without_opening_dashboard(monkeypatch, launcher):
    args = ["/Music/Test album", "123", "120", "435", "0", "300", "265", "660", "digest"]
    monkeypatch.setattr(sys, "argv", ["AutoSync", *backend.DRAG_WORKER, *args])
    monkeypatch.setattr(launcher, "drag_worker", lambda argv: 10 if argv == args else 1)

    def unexpected_dashboard(*args):
        raise AssertionError("The drag worker must not start the dashboard or consent flow.")

    monkeypatch.setattr(launcher, "QApplication", unexpected_dashboard)
    assert launcher.launch() == 10


def test_packaged_app_opens_gui_without_permission_preflight(monkeypatch, tmp_path, launcher):
    gui = Mock(return_value=0)
    monkeypatch.setattr(sys, "argv", ["AutoSync"])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(launcher, "QApplication", Mock())
    monkeypatch.setattr(launcher, "app_icon", Mock())
    monkeypatch.setattr(launcher, "main", gui)
    monkeypatch.chdir(tmp_path)
    assert launcher.launch() == 0
    gui.assert_called_once_with(["gui"])
    assert Path.cwd() == tmp_path / "Library/Application Support/Seventh Sun Studio/Engine DJ AutoSync"


def test_drag_worker_checks_target_before_starting_drag(monkeypatch):
    calls = []
    monkeypatch.setattr(drag, "check_target", lambda *args: calls.append(args))
    monkeypatch.setattr(drag, "drag", lambda *args: calls.append(args))
    assert drag.main(["/Music/Test album", "123", "120", "435", "0", "300", "265", "660", "digest"]) == 0
    assert calls == [(123, (0, 300, 265, 660), "digest"), (Path("/Music/Test album"), 123, (120, 435))]
