import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AppConfig:
    music_folders: list[str] = field(default_factory=list)
    target_playlist: str = "NAS Music"
    scan_interval_seconds: int = 60
    file_stability_seconds: int = 30
    recursive: bool = True
    auto_import: bool = True
    engine_databases: list[str] = field(default_factory=list)
    path_mappings: list[dict[str, str]] = field(default_factory=list)
    inventory_database: str = "data/library.db"
    import_batch_size: int = 10
    audio_extensions: list[str] = field(default_factory=lambda: [
        ".mp3", ".flac", ".wav", ".aiff", ".aif",
        ".m4a", ".aac", ".ogg", ".opus"
    ])

    @classmethod
    def load(cls, path: Path) -> "AppConfig":
        with path.open("r", encoding="utf-8-sig") as file:
            config = cls(**json.load(file))

        if config.scan_interval_seconds <= 0:
            raise ValueError("Scan interval must be positive.")

        if config.file_stability_seconds < 0:
            raise ValueError("File stability interval cannot be negative.")

        if not isinstance(config.inventory_database, str) or not config.inventory_database.strip():
            raise ValueError("Inventory database path must not be empty.")

        if type(config.import_batch_size) is not int or config.import_batch_size < 1:
            raise ValueError("Import batch size must be a positive integer.")

        return config

    def save(self, path: Path) -> None:
        from dataclasses import asdict

        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("w", encoding="utf-8") as file:
            json.dump(asdict(self), file, indent=4)
