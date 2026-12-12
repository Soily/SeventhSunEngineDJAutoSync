import logging

import pytest

from engine_dj_auto_sync import __version__
from engine_dj_auto_sync.__main__ import main
from engine_dj_auto_sync.core.config import AppConfig


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    yield

    logger = logging.getLogger("engine_dj_auto_sync")

    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)


def test_cli_help(capsys):
    assert main([]) == 0
    assert "init-config" in capsys.readouterr().out


def test_cli_version(capsys):
    with pytest.raises(SystemExit) as error:
        main(["--version"])

    assert error.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_create_configuration(tmp_path):
    path = tmp_path / "config.json"

    assert main([
        "--config", str(path),
        "init-config",
        "--folder", "C:/Music",
        "--playlist", "My Music"
    ]) == 0

    config = AppConfig.load(path)

    assert config.music_folders == ["C:/Music"]
    assert config.target_playlist == "My Music"


def test_existing_configuration_preserved(tmp_path):
    path = tmp_path / "config.json"

    original = AppConfig(
        music_folders=["C:/ExistingMusic"]
    )

    original.save(path)

    assert main([
        "--config", str(path),
        "init-config",
        "--folder", "C:/NewMusic"
    ]) == 1

    assert AppConfig.load(path) == original


def test_scan_success(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()

    track = music / "track.mp3"
    track.write_bytes(b"test audio data")

    config_path = tmp_path / "config.json"

    AppConfig(
        music_folders=[str(music)]
    ).save(config_path)

    assert main([
        "--config", str(config_path),
        "scan"
    ]) == 0

    log = (
        tmp_path / "logs" / "engine_dj_auto_sync.log"
    ).read_text(encoding="utf-8")

    assert "Music files: 1" in log
    assert "Errors: 0" in log
    assert track.read_bytes() == b"test audio data"


def test_scan_missing_folder(tmp_path):
    config_path = tmp_path / "config.json"

    AppConfig(
        music_folders=[str(tmp_path / "missing")]
    ).save(config_path)

    assert main([
        "--config", str(config_path),
        "scan"
    ]) == 1


def test_scan_missing_configuration():
    assert main(["scan"]) == 1


def test_scan_empty_configuration(tmp_path):
    config_path = tmp_path / "config.json"

    AppConfig().save(config_path)

    assert main([
        "--config", str(config_path),
        "scan"
    ]) == 1


def test_scan_invalid_configuration(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text("{invalid json", encoding="utf-8")

    assert main([
        "--config", str(config_path),
        "scan"
    ]) == 1


def test_cli_watch_once_and_status(tmp_path, capsys):
    music = tmp_path / "Music"
    music.mkdir()
    (music / "track.mp3").write_bytes(b"audio")

    AppConfig(
        music_folders=[str(music)],
        file_stability_seconds=0
    ).save(tmp_path / "config.json")

    assert main(["watch", "--once"]) == 0
    assert main(["watch", "--once"]) == 0
    assert main(["status"]) == 0

    output = capsys.readouterr().out

    assert "Active files:  1" in output
    assert "Ready files:   1" in output
    assert "Pending files: 0" in output


def test_cli_watch_missing_source(tmp_path):
    AppConfig(
        music_folders=[str(tmp_path / "missing")]
    ).save(tmp_path / "config.json")

    assert main(["watch", "--once"]) == 1
