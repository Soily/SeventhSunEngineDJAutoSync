import logging

from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.music_monitor import MusicMonitor


def test_monitor_detects_real_file(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()

    track = music / "track.mp3"
    track.write_bytes(b"test audio data")

    config = AppConfig(
        music_folders=[str(music)],
        file_stability_seconds=0
    )

    store = LibraryStore(tmp_path / "library.db")

    monitor = MusicMonitor(
        config,
        store,
        logging.getLogger("test_monitor")
    )

    changes = monitor.scan_once()

    assert changes.added == 1
    assert store.status()["pending"] == 1

    changes = monitor.scan_once()

    assert changes.stabilized == 1
    assert store.status()["ready"] == 1
    assert track.read_bytes() == b"test audio data"


def test_monitor_handles_missing_folder(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()

    track = music / "track.mp3"
    track.write_bytes(b"test")

    config = AppConfig(music_folders=[str(music)])
    store = LibraryStore(tmp_path / "library.db")

    monitor = MusicMonitor(
        config,
        store,
        logging.getLogger("test_monitor")
    )

    monitor.scan_once()

    track.unlink()
    music.rmdir()

    changes = monitor.scan_once()

    assert changes.skipped
    assert store.status()["active"] == 1
    assert store.status()["removed"] == 0
