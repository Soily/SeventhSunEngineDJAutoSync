"""Read-only inventory comparison. Results are advisory, never import commands."""
import ntpath
from .path_mapper import PosixPathMapper
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from .engine_library import EngineLibraryReader


@dataclass(frozen=True)
class TrackReference:
    identity: tuple[str, int]
    path: str
    analyzed: bool
    available: bool
    size: int | None


@dataclass
class EngineSnapshot:
    uuid: str
    tracks: list[TrackReference]
    playlist_ids: list[int]
    members: set[tuple[str, int]]
    direct_members: set[tuple[str, int]]
    tree: dict = field(default_factory=dict)
    memberships: dict = field(default_factory=dict)


def local_path(path, base, mapper):
    if not isinstance(path, str) or not path or '\x00' in path or '://' in path:
        return None
    if isinstance(mapper, PosixPathMapper):
        if ntpath.splitdrive(path)[0] or '\\' in path:
            return None
        resolved = mapper.resolve_engine_path(path, base)
        return resolved if mapper.paths.isabs(resolved) else None
    drive, tail = ntpath.splitdrive(path)
    if drive and not ntpath.isabs(path):
        return None
    resolved = mapper.resolve_engine_path(path, base)
    if not ntpath.splitdrive(resolved)[0] or not ntpath.isabs(resolved):
        return None
    return ntpath.normcase(ntpath.normpath(resolved))


def read_engine(path, mapper, playlist, playlist_id=None):
    reader = EngineLibraryReader(path, mapper)
    with reader.connection() as db:
        info = reader._read_info(db)
        cols = {r[1].lower() for r in db.execute('PRAGMA table_info(Track)')}
        streaming = ', streamingSource' if 'streamingsource' in cols else ', NULL'
        tracks = []
        for r in db.execute('SELECT id, path, isAnalyzed, isAvailable, fileBytes' + streaming + ' FROM Track'):
            if r[5] not in (None, '', 0, '0'):
                continue
            key = local_path(r[1], reader.library_directory, mapper)
            if key is not None:
                tracks.append(TrackReference((info.uuid.lower(), r[0]), key, r[2] == 1, r[3] == 1, r[4]))
        ids = [r[0] for r in db.execute('SELECT id, title FROM Playlist') if (r[0] == playlist_id if playlist_id is not None else (r[1] or '').casefold() == playlist.casefold())]
        if len(ids) > 1:
            raise ValueError(f'Ambiguous target playlist in {path}; specify --playlist-id.')
        tree = {r[0]: (r[1] or "", r[2]) for r in db.execute("SELECT id,title,parentListId FROM Playlist")}
        memberships = {}
        members, direct = set(), set()
        if ids:
            for r in db.execute('''WITH RECURSIVE tree(id) AS (SELECT id FROM Playlist WHERE id=? UNION SELECT p.id FROM Playlist p JOIN tree t ON p.parentListId=t.id) SELECT e.databaseUuid,e.trackId,e.listId FROM PlaylistEntity e JOIN tree t ON t.id=e.listId''', (ids[0],)):
                if r[0] is not None and r[1] is not None:
                    identity = (r[0].lower(), r[1])
                    memberships.setdefault(r[2], set()).add(identity)
                    members.add(identity)
                    if r[2] == ids[0]: direct.add(identity)
        return EngineSnapshot(info.uuid.lower(), tracks, ids, members, direct, tree, memberships)


def read_inventory(path):
    path = Path(path).absolute()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        return db.execute('SELECT path,size,status FROM music_files ORDER BY path').fetchall()


def compare(inventory, snapshots, mapper, roots=()):
    if not snapshots or not snapshots[0].playlist_ids:
        raise ValueError('Target playlist not found in primary Engine database (first configured database).')
    if len({s.uuid for s in snapshots}) != len(snapshots):
        raise ValueError('Duplicate Engine database UUID; select distinct databases.')
    # Primary database owns the target playlist. Other databases may mirror it.
    members = snapshots[0].members
    direct = snapshots[0].direct_members
    index = {}
    identities = set()
    for snap in snapshots:
        for track in snap.tracks:
            index.setdefault(track.path, []).append(track)
            identities.add(track.identity)
    root_keys = sorted({mapper.comparison_key(r) for r in roots}, key=len, reverse=True)
    counts = dict(ready=0, pending=0, removed=0, imported=0, not_imported=0,
                  in_playlist=0, not_in_playlist=0, in_root_playlist=0,
                  analyzed=0, unavailable=0, size_mismatch=0, duplicate_matches=0,
                  unresolved_playlist_members=len(members-identities))
    queue, seen = [], set()
    for path, size, status in inventory:
        if status in ('pending','removed'):
            counts[status] += 1
            continue
        if status != 'ready': raise ValueError(f'Unknown inventory status: {status}')
        key = local_path(path, '', mapper)
        if key is None: raise ValueError(f'Invalid ready inventory path: {path}')
        if key in seen: raise ValueError(f'Duplicate canonical ready inventory path: {path}')
        seen.add(key)
        counts['ready'] += 1
        matches = index.get(key, [])
        action = None
        if not matches:
            counts['not_imported'] += 1
            action = 'IMPORT_CANDIDATE'
        else:
            counts['imported'] += 1
            counts['duplicate_matches'] += len(matches)>1
            counts['analyzed'] += any(t.analyzed for t in matches)
            counts['unavailable'] += not any(t.available for t in matches)
            counts['size_mismatch'] += all(t.size not in (None,0,size) for t in matches)
            if any(t.identity in direct for t in matches): counts['in_root_playlist'] += 1
            if any(t.identity in members for t in matches): counts['in_playlist'] += 1
            else:
                counts['not_in_playlist'] += 1
                action = 'PLAYLIST_CANDIDATE'
        if action:
            relative = None
            for root in root_keys:
                if key.startswith(root.rstrip('\\')+'\\'):
                    relative = ntpath.relpath(mapper.map_path(path),root)
                    break
            queue.append(dict(action=action,path=path,size=size,relative_folder=ntpath.dirname(relative) if relative is not None else None,track_identities=[list(t.identity) for t in matches]))
    return counts, queue
