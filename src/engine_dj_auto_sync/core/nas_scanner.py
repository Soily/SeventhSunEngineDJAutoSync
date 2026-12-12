import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import AppConfig


@dataclass(frozen=True, slots=True)
class MusicFile:
    path: Path
    size: int
    modified_ns: int

    @property
    def extension(self) -> str:
        return self.path.suffix.lower()

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class ScanResult:
    files: list[MusicFile] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    scanned_directories: int = 0

    @property
    def total_files(self) -> int:
        return len(self.files)

    @property
    def total_size(self) -> int:
        return sum(file.size for file in self.files)

    @property
    def successful(self) -> bool:
        return not self.errors


class MusicScanner:
    def __init__(self, config: AppConfig):
        self.config = config
        self.extensions = {
            extension.lower()
            for extension in config.audio_extensions
        }

    def scan(self) -> ScanResult:
        result = ScanResult()
        seen = set()

        for folder in self.config.music_folders:
            root = Path(folder)

            try:
                root = root.resolve(strict=True)

                if not root.is_dir():
                    raise NotADirectoryError(str(root))

                self._scan_folder(root, result, seen)

            except OSError as error:
                result.errors.append(f"{folder}: {error}")

        result.files.sort(key=lambda file: str(file.path).casefold())

        return result

    def _scan_folder(
        self,
        root: Path,
        result: ScanResult,
        seen: set
    ) -> None:
        pending = [root]

        while pending:
            directory = pending.pop()

            try:
                with os.scandir(directory) as entries:
                    result.scanned_directories += 1

                    for entry in entries:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if self.config.recursive:
                                    pending.append(Path(entry.path))
                                continue

                            if not entry.is_file(follow_symlinks=False):
                                continue

                            path = Path(entry.path)

                            if path.suffix.lower() not in self.extensions:
                                continue

                            key = os.path.normcase(
                                os.path.abspath(path)
                            )

                            if key in seen:
                                continue

                            stat = entry.stat(follow_symlinks=False)

                            result.files.append(
                                MusicFile(
                                    path=path,
                                    size=stat.st_size,
                                    modified_ns=stat.st_mtime_ns
                                )
                            )

                            seen.add(key)

                        except OSError as error:
                            result.errors.append(
                                f"{entry.path}: {error}"
                            )

            except OSError as error:
                result.errors.append(f"{directory}: {error}")
