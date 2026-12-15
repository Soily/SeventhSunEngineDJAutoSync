import importlib
from pathlib import Path, PurePosixPath
from unittest.mock import Mock, call

import pytest


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("autosync_tasks")


def test_windows_development_tasks_keep_script_entry_points(runner, monkeypatch):
    monkeypatch.setattr(runner, "WINDOWS", True)
    monkeypatch.setattr(runner.sys, "platform", "win32")
    delegate = Mock(return_value=0)
    follow = Mock(return_value=0)
    monkeypatch.setattr(runner, "windows_script", delegate)
    monkeypatch.setattr(runner, "follow_log", follow)
    for action in (["setup", "--no-start"], ["start"], ["status"], ["log"], ["tests"], ["screen"],
                   ["autostart"], ["autostart", "--remove"]):
        assert runner.main(["--environment", "dev", *action]) == 0
    assert delegate.call_args_list == [
        call("Install-All.ps1", "-NoStart"),
        call("VSCode-AutoSync.ps1", "-Action", "Start"),
        call("VSCode-AutoSync.ps1", "-Action", "Status"),
        call("VSCode-AutoSync.ps1", "-Action", "Tests"),
        call("Show-DesktopScreenshot.ps1", "-Interpreter", str(runner.VENV_PYTHON.with_name("pythonw.exe"))),
        call("Install-AutoSync.ps1"),
        call("Uninstall-AutoSync.ps1"),
    ]
    follow.assert_called_once_with(runner.PROJECT / "logs/engine_dj_auto_sync.log")


def test_windows_production_uses_installed_profile_and_interpreter(runner, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(runner, "WINDOWS", True)
    monkeypatch.setattr(runner.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    profile = tmp_path / "SeventhSunStudio/EngineDJAutoSync/profile"
    profile.mkdir(parents=True)
    (profile / "config.json").write_text("{}")
    runtime = tmp_path / "Custom installation/runtime/9.8.7"
    runtime.mkdir(parents=True)
    (runtime / "python.exe").touch()
    (runtime / "pythonw.exe").touch()
    monkeypatch.setattr(runner, "windows_runtime", lambda: runtime)
    monkeypatch.setattr(runner, "VENV_PYTHON", tmp_path / "missing dev environment/python.exe")
    child = Mock(return_value=0)
    follow = Mock(return_value=0)
    launch = Mock(return_value=0)
    delegate = Mock(return_value=0)
    monkeypatch.setattr(runner.subprocess, "call", child)
    monkeypatch.setattr(runner, "follow_log", follow)
    monkeypatch.setattr(runner, "open_windows_production", launch)
    monkeypatch.setattr(runner, "windows_script", delegate)
    for action in (["start"], ["dashboard"], ["status"], ["log"], ["mode", "automatic"],
                   ["mode", "performance"], ["mode", "paused"], ["inspect"],
                   ["target-playlist"], ["playlists"], ["compare"], ["screen"]):
        assert runner.main(["--environment", "production", *action]) == 0
    follow.assert_called_once_with(profile / "logs/engine_dj_auto_sync.log")
    assert launch.call_args_list == [call(), call()]
    for actual, arguments in zip(child.call_args_list, [
        ["sync-status"], ["sync-mode", "automatic"], ["sync-mode", "performance"],
        ["sync-mode", "paused"], ["engine-inspect"], ["engine-inspect", "--target-playlist"],
        ["engine-inspect", "--list-playlists"], ["engine-compare"]], strict=True):
        assert actual == call([str(runtime / "python.exe"), "-m", "engine_dj_auto_sync", *arguments], cwd=profile)
    delegate.assert_called_once_with("Show-DesktopScreenshot.ps1", "-Interpreter", str(runtime / "pythonw.exe"))
    assert f"AutoSync environment: production | {profile}" in capsys.readouterr().out


def test_windows_production_missing_profile_does_not_use_checkout(runner, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "WINDOWS", True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    child = Mock()
    monkeypatch.setattr(runner, "app", child)
    with pytest.raises(ValueError, match="not configured"):
        runner.runtime_app("production", "sync-status")
    with pytest.raises(ValueError, match="profile not found"):
        runner.log("production")
    child.assert_not_called()


def test_windows_runtime_resolves_registered_version(runner, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    location = tmp_path / "custom installation"
    runtime = location / "runtime/9.8.7"
    runtime.mkdir(parents=True)
    (runtime / "python.exe").touch()
    registry = SimpleNamespace(HKEY_CURRENT_USER=object(), OpenKey=MagicMock(),
        QueryValueEx=lambda key, name: ({"InstallLocation": str(location), "DisplayVersion": "9.8.7"}[name], 1))
    monkeypatch.setitem(runner.sys.modules, "winreg", registry)
    assert runner.windows_runtime() == runtime
    (runtime / "python.exe").unlink()
    with pytest.raises(ValueError, match="runtime not found"):
        runner.windows_runtime()


@pytest.mark.parametrize("session", [0, 1])
def test_windows_production_launch_uses_interactive_desktop(runner, monkeypatch, tmp_path, session):
    profile = tmp_path / "profile"
    profile.mkdir()
    interpreter = tmp_path / "pythonw.exe"
    interpreter.touch()
    monkeypatch.setattr(runner, "windows_profile", lambda: profile)
    monkeypatch.setattr(runner, "windows_runtime", lambda: tmp_path)
    monkeypatch.setattr(runner, "windows_session", lambda: session)
    delegate = Mock(return_value=0)
    launch = Mock()
    monkeypatch.setattr(runner, "windows_script", delegate)
    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    assert runner.open_windows_production() == 0
    if session == 0:
        delegate.assert_called_once_with("Open-Production.ps1", "-Interpreter", str(interpreter), "-Profile", str(profile))
        launch.assert_not_called()
    else:
        launch.assert_called_once_with([str(interpreter), "-m", "engine_dj_auto_sync", "gui"], cwd=profile)
        delegate.assert_not_called()


@pytest.mark.parametrize("environment", ["dev", "production"])
def test_mac_runtime_tasks_use_selected_profile(runner, monkeypatch, tmp_path, environment):
    monkeypatch.setattr(runner, "WINDOWS", False)
    monkeypatch.setattr(runner.sys, "platform", "darwin")
    monkeypatch.setattr(runner, "mac_profile", lambda: tmp_path)
    launch = Mock(return_value=0)
    dev = Mock(return_value=0)
    runtime = Mock(return_value=0)
    follow = Mock(return_value=0)
    python = Mock(return_value=0)
    monkeypatch.setattr(runner, "open_macos_app", launch)
    monkeypatch.setattr(runner, "open_macos_development", dev)
    monkeypatch.setattr(runner, "runtime_app", runtime)
    monkeypatch.setattr(runner, "follow_log", follow)
    monkeypatch.setattr(runner, "python", python)
    for action in (["start"], ["dashboard"], ["status"], ["log"], ["mode", "automatic"],
                   ["mode", "performance"], ["mode", "paused"], ["inspect"],
                   ["target-playlist"], ["playlists"], ["compare"]):
        assert runner.main(["--environment", environment, *action]) == 0
    if environment == "production":
        assert launch.call_args_list == [call(), call(reveal=True)]
        dev.assert_not_called()
    else:
        assert dev.call_args_list == [call(), call()]
        launch.assert_not_called()
    assert runtime.call_args_list == [call(environment, "sync-status"), call(environment, "sync-mode", "automatic"),
        call(environment, "sync-mode", "performance"), call(environment, "sync-mode", "paused"), call(environment, "engine-inspect"),
        call(environment, "engine-inspect", "--target-playlist"), call(environment, "engine-inspect", "--list-playlists")]
    profile = tmp_path if environment == "production" else runner.PROJECT
    follow.assert_called_once_with(profile / "logs/engine_dj_auto_sync.log")
    python.assert_called_once_with(str(Path(runner.task_platform.__file__)), "compare", str(profile))


def test_mac_runtime_cli_uses_profile_as_working_directory(runner, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "WINDOWS", False)
    monkeypatch.setattr(runner.sys, "platform", "darwin")
    monkeypatch.setattr(runner, "mac_profile", lambda: tmp_path)
    exe = tmp_path / "python"
    exe.touch()
    monkeypatch.setattr(runner, "VENV_PYTHON", exe)
    (tmp_path / "config.json").write_text("{}")
    child = Mock(return_value=0)
    monkeypatch.setattr(runner.subprocess, "call", child)
    assert runner.runtime_app("production", "sync-status") == 0
    child.assert_called_once_with([str(exe), "-m", "engine_dj_auto_sync", "sync-status"], cwd=tmp_path)


def test_mac_runtime_cli_does_not_fall_back_to_checkout(runner, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "WINDOWS", False)
    monkeypatch.setattr(runner.sys, "platform", "darwin")
    monkeypatch.setattr(runner, "mac_profile", lambda: tmp_path)
    with pytest.raises(ValueError, match="not configured"):
        runner.runtime_app("production", "sync-status")


def test_mac_dev_launcher_uses_interactive_terminal(runner, monkeypatch, tmp_path):
    project = tmp_path / "project with spaces"
    project.mkdir()
    exe = project / "python"
    exe.touch()
    monkeypatch.setattr(runner, "PROJECT", project)
    monkeypatch.setattr(runner, "VENV_PYTHON", exe)
    child = Mock(return_value=0)
    monkeypatch.setattr(runner, "run", child)
    assert runner.open_macos_development() == 0
    launcher = project / "data/open-development.command"
    text = launcher.read_text()
    assert "cd '" + str(project) + "' || exit 1" in text
    assert "-m engine_dj_auto_sync gui" in text
    child.assert_called_once_with("/usr/bin/open", "-a", "Terminal", str(launcher))


def test_workspace_runtime_setting_applies_to_both_platforms(runner):
    import json
    config = json.loads((runner.PROJECT / ".vscode/settings.json").read_text())
    assert config["autosync.runtimeEnvironment"] in ("dev", "production")
    tasks = json.loads((runner.PROJECT / ".vscode/tasks.json").read_text())["tasks"]
    runtime = {"dashboard", "start", "status", "log", "mode", "inspect", "target-playlist", "playlists", "compare", "screen"}
    for task in tasks:
        args = task.get("args", [])
        if len(args) > 1 and args[1] in runtime:
            assert task["osx"]["args"][1:3] == ["--environment", "${config:autosync.runtimeEnvironment}"]
            assert task["windows"]["args"][2:4] == ["--environment", "${config:autosync.runtimeEnvironment}"]
            assert task["windows"]["args"][4:] == args[1:]
        else:
            assert "autosync.runtimeEnvironment" not in str(task)


def test_mac_autostart_registers_and_removes_only_its_own_login_item(runner, monkeypatch, tmp_path):
    import plistlib

    platform = runner.task_platform
    monkeypatch.setattr(platform.sys, "platform", "darwin")
    monkeypatch.setattr(platform.Path, "home", lambda: tmp_path)
    project = tmp_path / "checkout"
    project.mkdir()
    interpreter = project / "python"
    interpreter.touch()
    (project / "config.json").write_text('{"music_folders": ["/Volumes/Music"]}')
    platform.autostart(project, interpreter, remove=False)
    agent = tmp_path / "Library" / "LaunchAgents" / (platform.LAUNCH_LABEL + ".plist")
    original = agent.read_bytes()
    assert plistlib.loads(original)["ProgramArguments"] == [str(interpreter), "-m", "engine_dj_auto_sync", "tray"]
    with pytest.raises(ValueError, match="different checkout"):
        platform.autostart(tmp_path / "other", interpreter, remove=True)
    assert agent.read_bytes() == original
    platform.autostart(project, interpreter, remove=True)
    assert not agent.exists()


def test_macos_comparison_matches_local_tracks_and_playlist(runner, tmp_path, capsys):
    import json
    import sqlite3
    from contextlib import closing

    # SQLite files are local to the test host; the stored music paths model macOS.
    music = PurePosixPath("/Music")
    database = tmp_path / "Engine Library" / "Database2" / "m.db"
    database.parent.mkdir(parents=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executescript("""
            CREATE TABLE Information(uuid, schemaVersionMajor, schemaVersionMinor, schemaVersionPatch);
            INSERT INTO Information VALUES ('library', 3, 0, 0);
            CREATE TABLE Playlist(id, title, parentListId);
            INSERT INTO Playlist VALUES (1, 'Target', 0);
            CREATE TABLE PlaylistEntity(listId, trackId, databaseUuid);
            INSERT INTO PlaylistEntity VALUES (1, 2, 'LIBRARY');
            CREATE TABLE Track(id, path, filename, title, artist, fileBytes, isAnalyzed, isAvailable);
            INSERT INTO Track VALUES (2, '/Music/track.wav', 'track.wav', 'Track', '', 100, 1, 1);
        """)
    inventory = tmp_path / "inventory.db"
    with closing(sqlite3.connect(inventory)) as connection, connection:
        connection.execute("CREATE TABLE music_files(path, size, status)")
        connection.executemany("INSERT INTO music_files VALUES (?, 100, 'ready')", [
            (str(music / "track.wav"),),
            (str(music / "another.wav"),),
        ])
    (tmp_path / "config.json").write_text(json.dumps({
        "target_playlist": "Target",
        "music_folders": [str(music)],
        "engine_databases": [str(database)],
        "inventory_database": str(inventory),
    }))
    before = database.read_bytes()
    assert runner.task_platform.compare_macos(tmp_path) == 0
    output = capsys.readouterr().out
    assert '"correct": 1' in output
    assert '"missing_tracks": 1' in output
    assert database.read_bytes() == before


def test_mac_drop_target(runner):
    from mac_drop import locate
    region = (-1600, 300, 265, 580)
    title = 'AutoSync Test'
    row = dict(text=title, x=130/265, y=135/580, confidence=1)
    heading = dict(text='• Collection', y=.1)
    assert locate([heading, row], title, region) == (-1470, 435)
    for rows in ([row], [heading,row,row], [heading,dict(row,confidence=.5)],
                 [heading,dict(row,text='AutoSyric Test')]):
        with pytest.raises(ValueError):
            locate(rows, title, region)


def test_mac_expanded_playlist(runner):
    from mac_drop import locate, select
    from types import SimpleNamespace
    title = 'AutoSync Test'
    region = (0, 300, 265, 580)
    rows = [dict(text='• Collection', y=.11454), dict(text='• Stems', y=.17253),
            dict(text='• AutoSync Test', confidence=1, x=.4507936506, y=.2332447875),
            dict(text='House', y=.29051644)]
    assert locate(rows, title, region) == (119, 435)
    with pytest.raises(ValueError):
        locate(rows + [dict(rows[2], text=title)], title, region)
    h = SimpleNamespace(cfg=SimpleNamespace(target_playlist=title),
                        title_counts={'autosync test': 1, '• autosync test': 1})
    with pytest.raises(ValueError, match='not unique'):
        select(h, Path('Trance'))


@pytest.mark.parametrize("session", [0, 1])
def test_windows_installer_test_uses_interactive_desktop(runner, monkeypatch, session):
    monkeypatch.setattr(runner, "WINDOWS", True)
    monkeypatch.setattr(runner.sys, "platform", "win32")
    monkeypatch.setattr(runner, "windows_session", lambda: session)
    delegate = Mock(return_value=7)
    launch = Mock(return_value=8)
    monkeypatch.setattr(runner, "windows_script", delegate)
    monkeypatch.setattr(runner, "run", launch)
    builder = str(runner.PROJECT / "packaging/windows/build.py")
    if session == 0:
        assert runner.package(True) == 7
        delegate.assert_called_once_with("Test-Installer.ps1", "-Interpreter", runner.sys.executable,
                                         "-Builder", builder)
        launch.assert_not_called()
    else:
        assert runner.package(True) == 8
        launch.assert_called_once_with(runner.sys.executable, builder, "--test")
        delegate.assert_not_called()


def test_windows_installer_build_stays_in_current_session(runner, monkeypatch):
    monkeypatch.setattr(runner, "WINDOWS", True)
    monkeypatch.setattr(runner.sys, "platform", "win32")
    session = Mock(side_effect=AssertionError("Build must not need a desktop"))
    monkeypatch.setattr(runner, "windows_session", session)
    launch = Mock(return_value=0)
    monkeypatch.setattr(runner, "run", launch)
    assert runner.package(False) == 0
    launch.assert_called_once_with(runner.sys.executable, str(runner.PROJECT / "packaging/windows/build.py"))
    session.assert_not_called()
