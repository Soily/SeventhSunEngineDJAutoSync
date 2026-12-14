import os
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .nas_scanner import ScanResult


@dataclass(frozen=True)
class ScanChanges:
    added: int = 0
    modified: int = 0
    removed: int = 0
    stabilized: int = 0
    skipped: bool = False


class LibraryStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS music_files (
                    path_key TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    modified_ns INTEGER NOT NULL,
                    stable_since REAL NOT NULL,
                    first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    status TEXT NOT NULL
                        CHECK(status IN ('pending', 'ready', 'removed'))
                )
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS managed_tracks (
                    path_key TEXT NOT NULL, database_uuid TEXT NOT NULL,
                    track_id INTEGER NOT NULL, root_id INTEGER NOT NULL,
                    source_root TEXT NOT NULL, missing_since REAL,
                    PRIMARY KEY (database_uuid, track_id)
                )
            """)

            if 'primary_uuid' not in {row[1] for row in db.execute('PRAGMA table_info(managed_tracks)')}:
                db.execute('ALTER TABLE managed_tracks ADD COLUMN primary_uuid TEXT')

            if 'recovered_history' not in {row[1] for row in db.execute('PRAGMA table_info(managed_tracks)')}:
                db.execute('ALTER TABLE managed_tracks ADD COLUMN recovered_history INTEGER NOT NULL DEFAULT 0')

            db.execute("""CREATE TABLE IF NOT EXISTS activity (
                at REAL, operation TEXT, detail TEXT, seconds REAL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS removal_attempt (
                uuid TEXT, track INTEGER, PRIMARY KEY(uuid,track))""")

            db.execute("""CREATE TABLE IF NOT EXISTS move_cleanup (
                uuid TEXT, track INTEGER, evidence TEXT NOT NULL, submitted INTEGER DEFAULT 0,
                PRIMARY KEY(uuid,track))""")

            db.execute("""CREATE TABLE IF NOT EXISTS folder_cleanup (
                uuid TEXT, playlist INTEGER, evidence TEXT NOT NULL, action TEXT,
                PRIMARY KEY(uuid,playlist))""")

    def folder_cleanup_pending(self):
        with closing(self._connect()) as db:
            return bool(db.execute('SELECT 1 FROM folder_cleanup LIMIT 1').fetchone())

    def cleanup_pending(self):
        with closing(self._connect()) as db:
            return bool(db.execute('SELECT 1 FROM move_cleanup LIMIT 1').fetchone() or
                        db.execute('SELECT 1 FROM folder_cleanup LIMIT 1').fetchone())

    def activity(self, operation, detail, seconds=0):
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO activity VALUES (?,?,?,?)",
                       (time.time(), operation, detail, seconds))

    def record_imports(self, records, primary_uuid=None):
        with closing(self._connect()) as db, db:
            db.executemany("""
                INSERT OR REPLACE INTO managed_tracks
                (path_key, database_uuid, track_id, root_id, source_root, primary_uuid)
                VALUES (?, ?, ?, ?, ?, ?)
            """, [(*record, primary_uuid) for record in records])

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def path_key(path):
        return os.path.normcase(os.path.normpath(str(path)))

    def apply_scan(
        self,
        result: ScanResult,
        stability_seconds: int = 30,
        now: float | None = None
    ) -> ScanChanges:

        if not result.successful:
            return ScanChanges(skipped=True)

        now = time.time() if now is None else now

        added = modified = removed = stabilized = 0

        with closing(self._connect()) as db, db:
            existing = {
                row["path_key"]: row
                for row in db.execute("SELECT * FROM music_files")
            }

            seen = set()

            for file in result.files:
                key = self.path_key(file.path)
                seen.add(key)
                old = existing.get(key)

                if old is None:
                    db.execute("""
                        INSERT INTO music_files (
                            path_key, path, size, modified_ns,
                            stable_since, first_seen, last_seen,
                            status
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
                    """, (
                        key, str(file.path), file.size,
                        file.modified_ns, now, now, now
                    ))
                    added += 1
                    continue

                changed = (
                    old["size"] != file.size
                    or old["modified_ns"] != file.modified_ns
                    or old["status"] == "removed"
                )

                if changed:
                    db.execute("""
                        UPDATE music_files
                        SET path = ?, size = ?, modified_ns = ?,
                            stable_since = ?, last_seen = ?,
                            status = 'pending'
                        WHERE path_key = ?
                    """, (
                        str(file.path), file.size,
                        file.modified_ns, now, now, key
                    ))
                    modified += 1
                    continue

                status = old["status"]

                if (
                    status == "pending"
                    and file.size > 0
                    and now - old["stable_since"] >= stability_seconds
                ):
                    status = "ready"
                    stabilized += 1

                db.execute("""
                    UPDATE music_files
                    SET last_seen = ?, status = ?
                    WHERE path_key = ?
                """, (now, status, key))

            for key, old in existing.items():
                if key not in seen and old["status"] != "removed":
                    db.execute("""
                        UPDATE music_files
                        SET status = 'removed'
                        WHERE path_key = ?
                    """, (key,))
                    removed += 1

            db.execute("""
                UPDATE managed_tracks SET missing_since = ?
                WHERE missing_since IS NULL AND path_key IN
                    (SELECT path_key FROM music_files WHERE status='removed')
            """, (now,))
            db.execute("""
                UPDATE managed_tracks SET missing_since = NULL, recovered_history = 0
                WHERE missing_since IS NOT NULL AND path_key IN
                    (SELECT path_key FROM music_files WHERE status!='removed')
            """)

        return ScanChanges(
            added=added,
            modified=modified,
            removed=removed,
            stabilized=stabilized
        )

    def status(self) -> dict[str, int]:
        counts = {
            "pending": 0,
            "ready": 0,
            "removed": 0
        }

        with closing(self._connect()) as db:
            counts["managed_missing"] = db.execute(
                "SELECT COUNT(*) FROM managed_tracks WHERE missing_since IS NOT NULL"
            ).fetchone()[0]
            rows = db.execute("""
                SELECT status, COUNT(*) AS count
                FROM music_files
                GROUP BY status
            """)

            for row in rows:
                counts[row["status"]] = row["count"]

        counts["active"] = counts["pending"] + counts["ready"]
        counts["total"] = counts["active"] + counts["removed"]

        return counts

    def ready_paths(self) -> list[Path]:
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT path
                FROM music_files
                WHERE status = 'ready'
                ORDER BY path
            """)

            return [Path(row["path"]) for row in rows]
