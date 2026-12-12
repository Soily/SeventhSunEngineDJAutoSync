import json
import pytest

from engine_dj_auto_sync.core.config import AppConfig


def test_default_configuration():
    config = AppConfig()

    assert config.scan_interval_seconds == 60
    assert config.file_stability_seconds == 30
    assert config.recursive is True
    assert ".mp3" in config.audio_extensions
    assert ".flac" in config.audio_extensions


def test_configuration_roundtrip(tmp_path):
    path = tmp_path / "config.json"

    original = AppConfig(
        music_folders=["C:/Music", "//NAS/Music"],
        target_playlist="My Music",
        scan_interval_seconds=120
    )

    original.save(path)
    restored = AppConfig.load(path)

    assert restored == original


@pytest.mark.parametrize("interval", [0, -1, -60])
def test_invalid_scan_interval(tmp_path, interval):
    path = tmp_path / "config.json"

    path.write_text(
        json.dumps({"scan_interval_seconds": interval}),
        encoding="utf-8"
    )

    with pytest.raises(ValueError):
        AppConfig.load(path)


def test_invalid_stability_interval(tmp_path):
    path = tmp_path / "config.json"

    path.write_text(
        json.dumps({"file_stability_seconds": -1}),
        encoding="utf-8"
    )

    with pytest.raises(ValueError):
        AppConfig.load(path)


def test_missing_configuration(tmp_path):
    with pytest.raises(FileNotFoundError):
        AppConfig.load(tmp_path / "missing.json")
