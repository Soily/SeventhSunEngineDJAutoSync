from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.core.nas_scanner import MusicScanner


def create_file(path, content=b"test audio data"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_recursive_scan(tmp_path):
    create_file(tmp_path / "Artist A" / "track1.mp3")
    create_file(tmp_path / "Artist B" / "Album" / "track2.flac")
    create_file(tmp_path / "track3.wav")

    config = AppConfig(music_folders=[str(tmp_path)])
    result = MusicScanner(config).scan()

    assert result.successful
    assert result.total_files == 3
    assert result.scanned_directories == 4


def test_non_recursive_scan(tmp_path):
    create_file(tmp_path / "track1.mp3")
    create_file(tmp_path / "Album" / "track2.mp3")

    config = AppConfig(
        music_folders=[str(tmp_path)],
        recursive=False
    )

    result = MusicScanner(config).scan()

    assert result.total_files == 1
    assert result.files[0].name == "track1.mp3"


def test_audio_extension_filter(tmp_path):
    create_file(tmp_path / "track.MP3")
    create_file(tmp_path / "track.FLAC")
    create_file(tmp_path / "cover.jpg")
    create_file(tmp_path / "notes.txt")

    config = AppConfig(music_folders=[str(tmp_path)])
    result = MusicScanner(config).scan()

    assert result.total_files == 2

    assert {
        file.extension for file in result.files
    } == {".mp3", ".flac"}


def test_custom_extensions(tmp_path):
    create_file(tmp_path / "track.mp3")
    create_file(tmp_path / "track.flac")

    config = AppConfig(
        music_folders=[str(tmp_path)],
        audio_extensions=[".flac"]
    )

    result = MusicScanner(config).scan()

    assert result.total_files == 1
    assert result.files[0].extension == ".flac"


def test_multiple_music_folders(tmp_path):
    first = tmp_path / "Music1"
    second = tmp_path / "Music2"

    create_file(first / "track1.mp3")
    create_file(second / "track2.mp3")

    config = AppConfig(
        music_folders=[str(first), str(second)]
    )

    result = MusicScanner(config).scan()

    assert result.successful
    assert result.total_files == 2


def test_duplicate_paths(tmp_path):
    album = tmp_path / "Album"
    create_file(album / "track.mp3")

    config = AppConfig(
        music_folders=[
            str(tmp_path),
            str(album),
            str(tmp_path)
        ]
    )

    result = MusicScanner(config).scan()

    assert result.total_files == 1


def test_file_metadata(tmp_path):
    path = create_file(
        tmp_path / "track.mp3",
        b"1234567890"
    )

    config = AppConfig(music_folders=[str(tmp_path)])
    result = MusicScanner(config).scan()

    music_file = result.files[0]

    assert music_file.path == path.resolve()
    assert music_file.size == 10
    assert music_file.modified_ns == path.stat().st_mtime_ns
    assert result.total_size == 10


def test_missing_folder(tmp_path):
    config = AppConfig(
        music_folders=[str(tmp_path / "missing")]
    )

    result = MusicScanner(config).scan()

    assert not result.successful
    assert result.total_files == 0
    assert len(result.errors) == 1


def test_partial_scan_failure(tmp_path):
    create_file(tmp_path / "track.mp3")

    config = AppConfig(
        music_folders=[
            str(tmp_path / "missing"),
            str(tmp_path)
        ]
    )

    result = MusicScanner(config).scan()

    assert not result.successful
    assert result.total_files == 1
    assert len(result.errors) == 1


def test_empty_folder(tmp_path):
    config = AppConfig(music_folders=[str(tmp_path)])
    result = MusicScanner(config).scan()

    assert result.successful
    assert result.total_files == 0
    assert result.total_size == 0
