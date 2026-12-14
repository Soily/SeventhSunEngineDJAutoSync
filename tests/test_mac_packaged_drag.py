from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

from engine_dj_auto_sync.macos import backend, drag


def test_packaged_executable_dispatches_drag_without_opening_dashboard(monkeypatch):
    source = Path(__file__).resolve().parents[1] / "packaging/macos/launch.py"
    spec = spec_from_file_location("mac_installer_launcher", source)
    launcher = module_from_spec(spec)
    spec.loader.exec_module(launcher)
    args = ["/Music/Test album", "123", "120", "435", "0", "300", "265", "660", "digest"]
    monkeypatch.setattr(sys, "argv", ["AutoSync", *backend.DRAG_WORKER, *args])
    monkeypatch.setattr(launcher, "drag_worker", lambda argv: 10 if argv == args else 1)

    def unexpected_dashboard(*args):
        raise AssertionError("The drag worker must not start the dashboard or consent flow.")

    monkeypatch.setattr(launcher, "QApplication", unexpected_dashboard)
    assert launcher.launch() == 10


def test_drag_worker_checks_target_before_starting_drag(monkeypatch):
    calls = []
    monkeypatch.setattr(drag, "check_target", lambda *args: calls.append(args))
    monkeypatch.setattr(drag, "drag", lambda *args: calls.append(args))
    assert drag.main(["/Music/Test album", "123", "120", "435", "0", "300", "265", "660", "digest"]) == 0
    assert calls == [(123, (0, 300, 265, 660), "digest"), (Path("/Music/Test album"), 123, (120, 435))]
