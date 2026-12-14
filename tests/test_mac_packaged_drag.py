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


def test_permission_relaunch_uses_the_installed_bundle(monkeypatch, tmp_path, launcher):
    bundle = tmp_path / "Seventh Sun Engine DJ AutoSync.app"
    monkeypatch.setattr(launcher.sys, "executable", str(bundle / "Contents/MacOS/AutoSync"))
    popen = Mock()
    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    launcher.reopen_app()
    command = popen.call_args.args[0]
    assert command[:2] == ["/bin/sh", "-c"]
    assert command[-2:] == [str(launcher.os.getpid()), str(bundle.resolve())]
    assert '/usr/bin/open -n "$2"' in command[2]
    assert popen.call_args.kwargs["start_new_session"]


@pytest.mark.parametrize("result, expected", [
    (drag.Qt.DropAction.CopyAction, 0),
    (drag.Qt.DropAction.IgnoreAction, 11),
])
def test_drag_worker_checks_target_before_starting_drag(monkeypatch, result, expected):
    calls = []
    monkeypatch.setattr(drag, "check_target", lambda *args: calls.append(args))
    monkeypatch.setattr(drag, "drag", lambda *args: (calls.append(args), result)[1])
    assert drag.main(["/Music/Test album", "123", "120", "435", "0", "300", "265", "660", "digest"]) == expected
    assert calls == [(123, (0, 300, 265, 660), "digest"), (Path("/Music/Test album"), 123, (120, 435))]


@pytest.mark.parametrize("granted", [True, False])
def test_packaged_launcher_respects_permissions(
    monkeypatch, tmp_path, launcher, granted
):
    gui = Mock(return_value=0)
    authorize = Mock(return_value=granted)

    monkeypatch.setattr(sys, "argv", ["AutoSync"])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(launcher, "QApplication", Mock())
    monkeypatch.setattr(launcher, "app_icon", Mock())
    monkeypatch.setattr(launcher, "authorize", authorize)
    monkeypatch.setattr(launcher, "main", gui)
    monkeypatch.chdir(tmp_path)

    assert launcher.launch() == 0
    authorize.assert_called_once_with(launcher.reopen_app)

    if granted:
        gui.assert_called_once_with(["gui"])
    else:
        gui.assert_not_called()
