import logging
import time
from threading import Event

from .config import AppConfig
from .library_store import LibraryStore
from .nas_scanner import MusicScanner


class MusicMonitor:
    def __init__(
        self,
        config: AppConfig,
        store: LibraryStore,
        logger: logging.Logger
    ):
        self.config = config
        self.store = store
        self.logger = logger
        self.scanner = MusicScanner(config)
        self.stop_event = Event()

    def scan_once(self):
        started = time.monotonic()

        self.logger.info("Starting monitored music scan.")

        result = self.scanner.scan()

        changes = self.store.apply_scan(
            result,
            self.config.file_stability_seconds
        )

        if isinstance(self.store, LibraryStore):
            detail = ('Incomplete scan • inventory retained' if changes.skipped else
                      f'{result.total_files} files • {changes.added} new • {changes.modified} changed • '
                      f'{changes.removed} missing • {changes.stabilized} stabilized')
            self.store.activity('Scan', detail, time.monotonic() - started)
        if changes.skipped:
            self.logger.warning(
                "Scan incomplete. Existing library state preserved."
            )

            for error in result.errors:
                self.logger.error("%s", error)

            return changes

        status = self.store.status()

        self.logger.info(
            "Scan completed in %.2f seconds.",
            time.monotonic() - started
        )

        self.logger.info(
            "Files: %d | Added: %d | Modified: %d | "
            "Removed: %d | Stabilized: %d",
            result.total_files,
            changes.added,
            changes.modified,
            changes.removed,
            changes.stabilized
        )

        self.logger.info(
            "Library: %d active | %d pending | %d ready",
            status["active"],
            status["pending"],
            status["ready"]
        )

        return changes

    def run(self):
        self.logger.info(
            "Music monitor started. Scan interval: %d seconds.",
            self.config.scan_interval_seconds
        )

        try:
            while not self.stop_event.is_set():
                started = time.monotonic()

                self.scan_once()

                elapsed = time.monotonic() - started

                remaining = max(
                    1,
                    self.config.scan_interval_seconds - elapsed
                )

                self.stop_event.wait(remaining)

        except KeyboardInterrupt:
            self.logger.info("Stop requested.")

        finally:
            self.logger.info("Music monitor stopped.")

    def stop(self):
        self.stop_event.set()
