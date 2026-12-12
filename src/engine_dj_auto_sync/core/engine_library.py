import sqlite3
from contextlib import contextmanager, closing
from dataclasses import dataclass
from pathlib import Path
from .path_mapper import PathMapper


@dataclass(frozen=True, slots=True)
class EngineDatabaseInfo:
    path: Path
    uuid: str
    schema_version: str


@dataclass(frozen=True, slots=True)
class EngineTrack:
    id: int
    database_uuid: str
    stored_path: str
    resolved_path: str
    filename: str
    title: str
    artist: str
    size: int
    analyzed: bool
    available: bool

    @property
    def identity(self):
        return self.database_uuid, self.id


@dataclass(frozen=True, slots=True)
class EnginePlaylist:
    id: int
    title: str
    parent_id: int | None
    database_uuid: str


class EngineLibraryReader:
    def __init__(self, database_path, mapper=None, library_directory=None):
        self.database_path = Path(database_path).absolute()
        self.mapper = mapper or PathMapper()
        self.library_directory = library_directory or str(self.database_path.parent.parent)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.database_path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN')
            try:
                yield db
            finally:
                db.rollback()

    def _read_info(self, db):
        row = db.execute('SELECT uuid, schemaVersionMajor, schemaVersionMinor, schemaVersionPatch FROM Information LIMIT 1').fetchone()
        if row is None or not row['uuid']:
            raise ValueError('Missing database information.')
        return EngineDatabaseInfo(self.database_path, row['uuid'], '.'.join(str(row[c]) for c in ('schemaVersionMajor', 'schemaVersionMinor', 'schemaVersionPatch')))

    def information(self):
        with self.connection() as db:
            return self._read_info(db)

    def tracks(self):
        with self.connection() as db:
            info = self._read_info(db)
            rows = db.execute("SELECT id, path, filename, title, artist, fileBytes, isAnalyzed, isAvailable FROM Track WHERE path IS NOT NULL AND path != '' ORDER BY id")
            return [EngineTrack(r['id'], info.uuid, r['path'], self.mapper.resolve_engine_path(r['path'], self.library_directory), r['filename'] or '', r['title'] or '', r['artist'] or '', r['fileBytes'] or 0, r['isAnalyzed'] == 1, r['isAvailable'] == 1) for r in rows]

    def playlists(self):
        with self.connection() as db:
            info = self._read_info(db)
            return [EnginePlaylist(r['id'], r['title'] or '', r['parentListId'], info.uuid) for r in db.execute('SELECT id, title, parentListId FROM Playlist ORDER BY title, id')]

    def playlist_members(self, playlist_id, recursive=True):
        with self.connection() as db:
            if recursive:
                sql = '''WITH RECURSIVE tree(id) AS (SELECT id FROM Playlist WHERE id = ? UNION SELECT p.id FROM Playlist p JOIN tree t ON p.parentListId = t.id) SELECT DISTINCT e.databaseUuid, e.trackId FROM PlaylistEntity e JOIN tree t ON t.id = e.listId'''
            else:
                sql = 'SELECT DISTINCT databaseUuid, trackId FROM PlaylistEntity WHERE listId = ?'
            return {(r[0], r[1]) for r in db.execute(sql, (playlist_id,))}

    def statistics(self):
        with self.connection() as db:
            row = db.execute('SELECT COUNT(*), SUM(CASE WHEN isAnalyzed = 1 THEN 1 ELSE 0 END), SUM(CASE WHEN isAvailable = 1 THEN 1 ELSE 0 END) FROM Track').fetchone()
            return dict(total=row[0], analyzed=row[1] or 0, available=row[2] or 0)
