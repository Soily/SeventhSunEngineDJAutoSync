import ntpath
import os
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AppConfig:
    music_folders: list[str] = field(default_factory=list)
    target_playlist: str = "NAS Music"
    target_playlist_id: int | None = None
    target_database_uuid: str = ""
    remove_missing: bool = True
    removal_delay_seconds: int = 60
    detect_moves: bool = True
    scan_interval_seconds: int = 60
    file_stability_seconds: int = 30
    recursive: bool = True
    auto_import: bool = True
    engine_databases: list[str] = field(default_factory=list)
    path_mappings: list[dict[str, str]] = field(default_factory=list)
    inventory_database: str = "data/library.db"
    import_batch_size: int = 10
    startup_mode: str = "performance"
    minimum_idle_seconds: int = 5
    engine_executable: str = ""
    engine_render_backend: str = "default"
    display_resolution: list[int] | None = None
    source_playlist_paths: dict[str, list[str]] = field(default_factory=dict)
    audio_extensions: list[str] = field(default_factory=lambda: [
        ".mp3", ".flac", ".wav", ".aiff", ".aif",
        ".m4a", ".aac", ".ogg", ".opus"
    ])

    @classmethod
    def load(cls, path: Path) -> "AppConfig":
        with path.open("r", encoding="utf-8-sig") as file:
            return cls.from_dict(json.load(file))

    @classmethod
    def from_dict(cls, data):
        config = cls(**data)

        if type(config.removal_delay_seconds) is not int or config.removal_delay_seconds < 0:
            raise ValueError('Removal delay must be a nonnegative integer.')
        if type(config.remove_missing) is not bool or type(config.detect_moves) is not bool:
            raise ValueError('Removal settings require boolean values.')
        if config.target_playlist_id is not None and (
                type(config.target_playlist_id) is not int or not isinstance(config.target_database_uuid, str) or not config.target_database_uuid):
            raise ValueError('Choose a playlist in the primary library.')
        if config.scan_interval_seconds <= 0:
            raise ValueError("Scan interval must be positive.")

        if config.file_stability_seconds < 0:
            raise ValueError("File stability interval cannot be negative.")

        if not isinstance(config.inventory_database, str) or not config.inventory_database.strip():
            raise ValueError("Inventory database path must not be empty.")

        if type(config.import_batch_size) is not int or config.import_batch_size < 1:
            raise ValueError("Import batch size must be a positive integer.")

        if config.startup_mode not in ("automatic", "performance", "paused"):
            raise ValueError("Invalid startup_mode.")
        if type(config.minimum_idle_seconds) is not int or config.minimum_idle_seconds < 0:
            raise ValueError("minimum_idle_seconds must be a nonnegative integer.")
        if not isinstance(config.engine_executable, str):
            raise ValueError("engine_executable must be a string.")

        if config.engine_render_backend not in ("default", "software"):
            raise ValueError("engine_render_backend must be default or software.")
        resolution = config.display_resolution
        if resolution is not None and (not isinstance(resolution, list) or len(resolution) != 2 or
                any(type(n) is not int or n <= 0 for n in resolution)):
            raise ValueError("display_resolution must be null or [width, height] in pixels.")

        if not isinstance(config.source_playlist_paths, dict) or any(
            not isinstance(k, str) or not isinstance(v, list) or any(not isinstance(n, str) or not n.strip() for n in v)
            for k, v in config.source_playlist_paths.items()
        ):
            raise ValueError("source_playlist_paths must map source folders to lists of existing playlist names.")

        return config

    def save(self, path: Path) -> None:
        from dataclasses import asdict

        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("w", encoding="utf-8") as file:
            json.dump(asdict(self), file, indent=4)


def source_databases(configured, folders):
    """Keep playlist authority explicit. Discover only local Windows source volumes."""
    paths = list(configured)
    if os.name != 'nt' or not paths:
        return paths
    return append_drive_databases(paths, folders, local_database)


def local_database(path):
    import ctypes
    # Avoid probing mapped network drives. Removable media can hold Engine tracks.
    if ctypes.windll.kernel32.GetDriveTypeW(ntpath.splitdrive(path)[0] + '\\') not in (2, 3):
        return False
    try:
        os.stat(path)
    except FileNotFoundError:
        return False
    return True


def append_drive_databases(paths, folders, available):
    result = list(paths)
    seen = {ntpath.normcase(ntpath.normpath(p)) for p in paths}
    for folder in folders:
        drive, tail = ntpath.splitdrive(folder)
        if len(drive) != 2 or not drive.endswith(':') or not tail.startswith(('\\', '/')):
            continue
        path = drive + r'\Engine Library\Database2\m.db'
        key = ntpath.normcase(path)
        if key not in seen and available(path):
            result.append(path)
        seen.add(key)
    return result
