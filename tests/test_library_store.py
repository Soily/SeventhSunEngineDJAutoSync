from pathlib import Path

from engine_dj_auto_sync.core.library_store import LibraryStore
from engine_dj_auto_sync.core.nas_scanner import MusicFile, ScanResult


def music_file(name="track.mp3", size=100, modified=1):
    return MusicFile(
        path=Path(name),
        size=size,
        modified_ns=modified
    )


def scan(*files):
    return ScanResult(files=list(files))


def test_new_file_is_pending(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    changes = store.apply_scan(scan(music_file()), now=100)

    assert changes.added == 1
    assert store.status()["pending"] == 1
    assert store.ready_paths() == []


def test_file_stabilization(tmp_path):
    store = LibraryStore(tmp_path / "library.db")
    result = scan(music_file())

    store.apply_scan(result, now=100)
    store.apply_scan(result, now=120)

    assert store.status()["pending"] == 1

    changes = store.apply_scan(result, now=131)

    assert changes.stabilized == 1
    assert store.status()["ready"] == 1
    assert store.ready_paths() == [Path("track.mp3")]


def test_growing_file_remains_pending(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    store.apply_scan(
        scan(music_file(size=100)), now=100
    )

    changes = store.apply_scan(
        scan(music_file(size=200)), now=140
    )

    assert changes.modified == 1
    assert store.status()["pending"] == 1

    store.apply_scan(
        scan(music_file(size=200)), now=160
    )

    assert store.status()["ready"] == 0

    store.apply_scan(
        scan(music_file(size=200)), now=171
    )

    assert store.status()["ready"] == 1


def test_zero_byte_file_not_ready(tmp_path):
    store = LibraryStore(tmp_path / "library.db")
    result = scan(music_file(size=0))

    store.apply_scan(result, now=100)
    store.apply_scan(result, now=200)

    assert store.status()["pending"] == 1
    assert store.status()["ready"] == 0


def test_modification_detected(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    store.apply_scan(
        scan(music_file(modified=1)), now=100
    )

    store.apply_scan(
        scan(music_file(modified=1)), now=140
    )

    changes = store.apply_scan(
        scan(music_file(modified=2)), now=150
    )

    assert changes.modified == 1
    assert store.status()["pending"] == 1
    assert store.status()["ready"] == 0


def test_removed_file_detected(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    store.apply_scan(scan(music_file()), now=100)

    changes = store.apply_scan(scan(), now=200)

    assert changes.removed == 1
    assert store.status()["removed"] == 1
    assert store.status()["active"] == 0


def test_removed_file_restored(tmp_path):
    store = LibraryStore(tmp_path / "library.db")
    result = scan(music_file())

    store.apply_scan(result, now=100)
    store.apply_scan(scan(), now=200)
    store.apply_scan(result, now=300)

    assert store.status()["removed"] == 0
    assert store.status()["pending"] == 1
    assert store.status()["total"] == 1


def test_failed_scan_preserves_library(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    store.apply_scan(scan(music_file()), now=100)

    before = store.status()

    changes = store.apply_scan(
        ScanResult(errors=["NAS unavailable"]),
        now=200
    )

    assert changes.skipped
    assert store.status() == before


def test_partial_scan_preserves_library(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    store.apply_scan(
        scan(music_file("existing.mp3")), now=100
    )

    changes = store.apply_scan(
        ScanResult(
            files=[music_file("new.mp3")],
            errors=["Directory unavailable"]
        ),
        now=200
    )

    assert changes.skipped
    assert store.status()["total"] == 1
    assert store.status()["removed"] == 0


def test_persistence_after_restart(tmp_path):
    database = tmp_path / "library.db"

    first = LibraryStore(database)
    first.apply_scan(scan(music_file()), now=100)

    second = LibraryStore(database)

    assert second.status()["pending"] == 1

    second.apply_scan(scan(music_file()), now=140)

    assert second.status()["ready"] == 1


def test_unchanged_files_not_duplicated(tmp_path):
    store = LibraryStore(tmp_path / "library.db")
    result = scan(music_file())

    store.apply_scan(result, now=100)
    store.apply_scan(result, now=140)

    changes = store.apply_scan(result, now=180)

    assert changes.added == 0
    assert changes.modified == 0
    assert changes.stabilized == 0
    assert store.status()["total"] == 1


def test_new_file_in_existing_library(tmp_path):
    store = LibraryStore(tmp_path / "library.db")

    first = music_file("existing.mp3")
    second = music_file("new.mp3")

    store.apply_scan(scan(first), now=100)
    store.apply_scan(scan(first), now=140)

    changes = store.apply_scan(
        scan(first, second), now=180
    )

    assert changes.added == 1
    assert store.status()["ready"] == 1
    assert store.status()["pending"] == 1
