import importlib
from pathlib import Path
from unittest.mock import Mock, call

import pytest


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("autosync_tasks")


def test_windows_tasks_keep_existing_script_entry_points(runner, monkeypatch):
    monkeypatch.setattr(runner, "WINDOWS", True)
    delegate = Mock(return_value=0)
    monkeypatch.setattr(runner, "windows_script", delegate)
    for action in (["setup", "--no-start"], ["start"], ["status"], ["log"], ["tests"], ["screen"],
                   ["autostart"], ["autostart", "--remove"]):
        assert runner.main(action) == 0
    assert delegate.call_args_list == [
        call("Install-All.ps1", "-NoStart"),
        call("VSCode-AutoSync.ps1", "-Action", "Start"),
        call("VSCode-AutoSync.ps1", "-Action", "Status"),
        call("VSCode-AutoSync.ps1", "-Action", "Log"),
        call("VSCode-AutoSync.ps1", "-Action", "Tests"),
        call("Show-DesktopScreenshot.ps1"),
        call("Install-AutoSync.ps1"),
        call("Uninstall-AutoSync.ps1"),
    ]


def test_mac_run_and_status_use_the_common_application_cli(runner, monkeypatch):
    monkeypatch.setattr(runner, "WINDOWS", False)
    app = Mock(return_value=0)
    monkeypatch.setattr(runner, "app", app)
    assert runner.main(["start"]) == 0
    assert runner.main(["status"]) == 0
    assert app.call_args_list == [call("watch"), call("sync-status")]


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

    music = tmp_path / "Music"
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
            INSERT INTO Track VALUES (2, '../Music/track.wav', 'track.wav', 'Track', '', 100, 1, 1);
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
        "engine_databases": [str(database)],
        "inventory_database": str(inventory),
    }))
    before = database.read_bytes()
    assert runner.task_platform.compare_macos(tmp_path) == 0
    assert "Matched: 1 | Missing: 1 | Not in playlist: 0 | Needs review: 0" in capsys.readouterr().out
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
