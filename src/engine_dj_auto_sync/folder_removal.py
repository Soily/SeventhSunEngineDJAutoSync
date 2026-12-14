"""Identity-based removal of complete mirror playlists; Engine DBs are read-only.

A durable journal records the exact branch and track identities before delivery.
Native adapters select all in a verified playlist, not individual song titles.
"""
from collections import defaultdict
from contextlib import closing
import json
import os
import sqlite3
from pathlib import Path
import time

from .core.config import source_databases
from .core.engine_library import EngineLibraryReader
from .core.hierarchy import within
from .core.nas_scanner import MusicScanner
from .core.path_mapper import PosixPathMapper


def identity(row):
    return row['database_uuid'], row['track_id']


def subtree(h, pid):
    result, todo = set(), [pid]
    while todo:
        child = todo.pop()
        if child in result or child not in h.tree:
            raise ValueError('Invalid playlist tree.')
        result.add(child)
        todo.extend(i for ids in h.children[child].values() for i in ids)
    return result


def folder_missing(path):
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    return False


def branch_members(batch, h, ids):
    """Include raw memberships even if the hierarchy reader excludes invalid IDs."""
    path = source_databases(batch.cfg.engine_databases, batch.cfg.music_folders)[0]
    reader = EngineLibraryReader(path)
    result = defaultdict(set)
    with reader.connection() as db:
        if reader._read_info(db).uuid.lower() != h.primary.uuid.lower():
            raise ValueError('Primary library changed.')
        for pid, uuid, track in db.execute('SELECT listId,databaseUuid,trackId FROM PlaylistEntity'):
            if pid not in ids:
                continue
            if not uuid or track is None:
                raise ValueError('Unresolved playlist member.')
            key = (uuid.lower(), track)
            if key in result[pid]:
                raise ValueError('Duplicate playlist member.')
            result[pid].add(key)
    if any(result.get(pid, set()) != h.primary.memberships.get(pid, set()) for pid in ids):
        raise ValueError('Playlist membership changed.')
    return result


def folder_options(batch, h, row):
    root = row['source_root']
    if root not in h.base or row['root_id'] != h.root:
        return
    paths = batch.mapper.paths
    folder = paths.dirname(row['path'])
    options = []
    direct = True
    while folder and batch.mapper.comparison_key(folder) != root:
        key = batch.mapper.comparison_key(folder)
        if not within(key, root, paths.sep):
            break
        rel = paths.relpath(key, root)
        dest = list(h.base[root]) + rel.split(paths.sep)
        pid = h.resolve(dest)
        if pid is not None:
            # Never remove a configured source playlist or its ancestors.
            if any(tuple(p.casefold() for p in dest) == tuple(p.casefold() for p in base[:len(dest)])
                   for base in h.base.values() if len(base) >= len(dest)):
                break
            missing = folder_missing(folder)
            if missing or direct:
                options.append((folder, dest, pid, missing))
            if not missing:
                break
        parent = paths.dirname(folder)
        if parent == folder:
            break
        folder = parent
        direct = False
    yield from reversed(options)


def plan_folders(batch, store, h, eligible, excluded=()):
    from .removal import check_source
    if not batch.cfg.recursive or len(set(h.library_ids)) != len(h.library_ids):
        return []
    # Only use a real native filesystem. Test or remote Windows path strings
    # on POSIX must not masquerade as an absent directory.
    if (os.name == 'nt') == isinstance(batch.mapper, PosixPathMapper):
        return []
    eligible = {identity(r): dict(r) for r, reason in eligible
                if not reason and r['submitted'] is None and 'move_to' not in r.keys()
                and identity(r) not in excluded}
    plans, seen, taken = [], set(), set()
    for row in eligible.values():
        if identity(row) in taken:
            continue
        try:
            options = list(folder_options(batch, h, row))
        except (OSError, ValueError):
            continue
        for folder, dest, pid, remove_playlist in options:
            if pid in seen:
                continue
            seen.add(pid)
            try:
                ids = subtree(h, pid)
                memberships = branch_members(batch, h, ids)
                members = set().union(*memberships.values()) if memberships else set()
                if (not members or not members <= eligible.keys() or members & taken
                        or (not remove_playlist and len(members) < 2)):
                    continue
                rows = [eligible[k] for k in sorted(members)]
                key = batch.mapper.comparison_key(folder)
                if any(r['source_root'] != row['source_root'] or
                       not within(batch.mapper.comparison_key(r['path']), key, batch.mapper.paths.sep)
                       or check_source(batch, r) for r in rows):
                    continue
                # Each track must belong to its actual direct mirror playlist.
                if any(identity(r) not in memberships.get(h.resolve(list(h.base[r['source_root']]) +
                    batch.mapper.paths.relpath(batch.mapper.paths.dirname(batch.mapper.comparison_key(r['path'])),
                                               r['source_root']).split(batch.mapper.paths.sep)), set()) for r in rows):
                    continue
                plan = dict(folder=str(folder), destination=dest, playlist_id=pid,
                            remove_playlist=remove_playlist,
                            source_root=row['source_root'], root_id=h.root,
                            libraries=h.library_ids, primary_uuid=h.primary.uuid.lower(),
                            tree=[[i, *h.tree[i]] for i in sorted(ids)], rows=rows)
                validate(batch, plan, h=h)
            except (OSError, ValueError):
                continue
            plans.append(plan)
            taken.update(members)
            break
    return plans


def absent_identities(batch, plan):
    """Verify all IDs and all references in one read per configured library."""
    wanted = {identity(r) for r in plan['rows']}
    remaining = set()
    uuids = []
    for path in source_databases(batch.cfg.engine_databases, batch.cfg.music_folders):
        reader = EngineLibraryReader(path)
        with reader.connection() as db:
            uuid = reader._read_info(db).uuid.lower()
            uuids.append(uuid)
            remaining.update((uuid, r[0]) for r in db.execute('SELECT id FROM Track') if (uuid,r[0]) in wanted)
            by_id = defaultdict(set)
            for k in wanted:
                by_id[k[1]].add(k)
            for owner, track in db.execute('SELECT databaseUuid,trackId FROM PlaylistEntity'):
                if track in by_id:
                    remaining.update(k for k in by_id[track] if not owner or k[0] == owner.lower())
    if uuids != plan['libraries'] or len(set(uuids)) != len(uuids) or not {k[0] for k in wanted} <= set(uuids):
        raise ValueError('Engine library set changed.')
    return wanted - remaining


def validate(batch, plan, *, h=None, scan=False, check_idle=True):
    from .removal import check_source
    h = h or batch.hierarchy()
    if (not batch.cfg.remove_missing or not batch.cfg.recursive or
            h.library_ids != plan['libraries'] or h.root != plan['root_id'] or
            h.primary.uuid.lower() != plan['primary_uuid'] or
            h.resolve(plan['destination']) != plan['playlist_id']):
        raise ValueError('Folder removal target or settings changed.')
    if plan['remove_playlist'] and not folder_missing(plan['folder']):
        raise ValueError('Deleted folder returned.')
    if plan['source_root'] not in h.base:
        raise ValueError('Source no longer configured.')
    key = batch.mapper.comparison_key(plan['folder'])
    expected = list(h.base[plan['source_root']]) + batch.mapper.paths.relpath(key,plan['source_root']).split(batch.mapper.paths.sep)
    if h.resolve(expected) != plan['playlist_id'] or key == plan['source_root']:
        raise ValueError('Folder-to-playlist mapping changed.')
    if plan['remove_playlist'] and any(within(k, key, batch.mapper.paths.sep) for k in h.rows):
        raise ValueError('Active inventory exists in deleted folder.')
    ids = subtree(h, plan['playlist_id'])
    if ids != {r[0] for r in plan['tree']} or not h.branch_titles_match(plan['tree']):
        raise ValueError('Playlist branch changed.')
    memberships = branch_members(batch, h, ids)
    wanted = {identity(r): r for r in plan['rows']}
    gone = absent_identities(batch, plan)
    members = set().union(*memberships.values()) if memberships else set()
    if members != set(wanted) - gone:
        raise ValueError('Playlist contains foreign tracks or changed memberships.')
    with closing(sqlite3.connect(Path(batch.inventory).absolute().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        journal_rows = {(r['database_uuid'],r['track_id']):r for r in db.execute('''
            SELECT m.*,f.path,f.size,f.modified_ns,f.status FROM managed_tracks m JOIN music_files f USING(path_key)
            WHERE m.missing_since IS NOT NULL AND f.status='removed' ''')}
    for k, row in wanted.items():
        if (row['source_root'] != plan['source_root'] or row['root_id'] != h.root or
                (row['primary_uuid'] or k[0]) != h.primary.uuid.lower() or check_source(batch, row)):
            raise ValueError('Source scope or availability changed.')
        if k not in gone:
            record = journal_rows.get(k)
            if record is None or any(record[f] != row[f] for f in ('path_key','path','size','modified_ns','root_id','source_root','primary_uuid','missing_since')):
                raise ValueError('Managed missing identity changed.')
            if time.time()-record['missing_since'] < batch.cfg.removal_delay_seconds:
                raise ValueError('Removal grace period changed.')
            matches = h.index.get(batch.mapper.comparison_key(row['path']), [])
            if len(matches) != 1 or matches[0].identity != k or matches[0].size != row['size']:
                raise ValueError('Track path, identity or size changed.')
    if scan:
        current = MusicScanner(batch.cfg).scan()
        if not current.successful or not current.files:
            raise ValueError('Source scan incomplete or empty.')
        fingerprints = {(f.size, f.modified_ns) for f in current.files}
        if batch.cfg.detect_moves and any((r['size'],r['modified_ns']) in fingerprints for r in wanted.values()):
            raise ValueError('Possible move detected before folder removal.')
    if check_idle and not batch.can_submit():
        raise ValueError('Automatic session not idle.')
    return h, memberships, gone


def action_for(h, memberships, plan):
    """The documented parent playlist view includes its descendants."""
    members = set().union(*memberships.values()) if memberships else set()
    if not members:
        if not plan['remove_playlist']:
            return None
        return dict(kind='playlist', playlist_id=plan['playlist_id'],
                    navigation=h.navigation(plan['destination']), count=0, identities=[])
    return dict(kind='tracks', playlist_id=plan['playlist_id'],
                navigation=h.navigation(plan['destination']), count=len(members),
                identities=[list(k) for k in sorted(members)])


def validate_action(batch, plan, action, *, check_idle=True, scan=True):
    h, members, gone = validate(batch, plan, scan=scan, check_idle=check_idle)
    if action_for(h, members, plan) != action:
        raise ValueError('Native folder action changed.')


def native_deliver(batch, plan, action):
    if isinstance(batch.mapper, PosixPathMapper):
        from .macos.folder_removal import deliver
        return deliver(batch, plan, action)
    from .windows_folder_removal import deliver
    return deliver(batch, plan, action)


def retire(store, plan, gone):
    with closing(store._connect()) as db, db:
        db.executemany('DELETE FROM managed_tracks WHERE database_uuid=? AND track_id=?', gone)
        db.executemany('DELETE FROM removal_attempt WHERE uuid=? AND track=?', gone)


def save(store, plan, action=None):
    with closing(store._connect()) as db, db:
        db.execute('INSERT OR REPLACE INTO folder_cleanup VALUES (?,?,?,?)',
                   (plan['primary_uuid'], plan['playlist_id'], json.dumps(plan), json.dumps(action) if action else None))


def finish(store, plan):
    with closing(store._connect()) as db, db:
        db.execute('DELETE FROM folder_cleanup WHERE uuid=? AND playlist=?', (plan['primary_uuid'],plan['playlist_id']))


def playlist_absent(batch, plan):
    # A renamed/moved playlist is not an absent playlist. Check all old IDs.
    h = batch.hierarchy()
    if h.library_ids != plan['libraries'] or h.root != plan['root_id']:
        raise ValueError('Library changed during playlist removal.')
    ids = {i for i, _, _ in plan['tree']}
    if ids & h.tree.keys():
        return False
    reader = EngineLibraryReader(source_databases(batch.cfg.engine_databases, batch.cfg.music_folders)[0])
    with reader.connection() as db:
        return not any(r[0] in ids for r in db.execute('SELECT listId FROM PlaylistEntity'))


def reconcile_folders(batch, store, candidates, deliver=native_deliver):
    """Return (native action attempted, note, identities reserved by journals)."""
    with closing(store._connect()) as db:
        records = db.execute('SELECT evidence,action FROM folder_cleanup ORDER BY rowid').fetchall()
    pending = [(json.loads(r[0]), json.loads(r[1]) if r[1] else None) for r in records]
    reserved = {identity(r) for plan, _ in pending for r in plan['rows']}
    if candidates:
        for plan in plan_folders(batch, store, batch.hierarchy(), candidates, reserved):
            save(store, plan)
            pending.append((plan,None))
            reserved.update(identity(r) for r in plan['rows'])
    note = ''
    for plan, action in pending:
        try:
            h = batch.hierarchy()
            if h.root != plan["root_id"] or h.primary.uuid.lower() != plan["primary_uuid"]:
                raise ValueError("Folder cleanup target changed.")
            gone = absent_identities(batch, plan)
            retire(store, plan, gone)
            if plan['remove_playlist'] and len(gone) == len(plan['rows']) and playlist_absent(batch,plan):
                finish(store, plan)
                batch.log.info('Verified deleted folder and playlist branch: %s (%d tracks)', plan['folder'],len(gone))
                store.activity('Verified folder removal', plan['folder'])
                continue
            if action and action['kind'] == 'playlist':
                note = 'Playlist removal unconfirmed • no blind replay'
                continue
            if action:
                requested = {tuple(k) for k in action['identities']}
                confirmed = requested & gone
                if not confirmed:
                    note = 'Folder track removal unconfirmed • no blind replay'
                    continue
                # Real DB progress authorizes a fresh plan for remaining IDs;
                # a command without any observed progress is never replayed.
                batch.log.info('Verified folder Collection removal: %d/%d tracks • %s',len(confirmed),action['count'],plan['folder'])
                save(store,plan)
                action = None
            if plan['remove_playlist'] and not action and not folder_missing(plan['folder']):
                finish(store,plan)
                reserved.difference_update(identity(r) for r in plan['rows'])
                note = 'Folder restored; cancelled pending cleanup'
                continue
            h, members, gone = validate(batch, plan)
            action = action_for(h, members, plan)
            if action is None:
                finish(store,plan)
                batch.log.info('Verified complete playlist track removal (playlist retained): %s',plan['folder'])
                continue
            validate_action(batch, plan, action, scan=False)
        except (OSError, ValueError, sqlite3.Error) as exc:
            note = 'Folder removal deferred: ' + str(exc)
            batch.log.info('%s • %s',note,plan['folder'])
            continue
        # Journal BEFORE any native delivery. A crash or uncertain click can
        # never cause an automatic replay of a destructive UI command.
        save(store, plan, action)
        batch.log.info('Submitting folder removal: %s • %s • %d tracks', action['kind'], plan['folder'],action['count'])
        result = deliver(batch, plan, action)
        if result.startswith('deferred'):
            save(store,plan)
            note = 'Folder removal ' + result
            # The native adapter guarantees no removal command was submitted.
            # An unrelated group can continue if the session is still idle.
            if getattr(batch, "removal_hold", None) or not batch.can_submit():
                return True,note,reserved
            continue
        for i in range(12):
            gone = absent_identities(batch, plan)
            if action['kind'] == 'tracks' and {tuple(k) for k in action['identities']} <= gone:
                retire(store,plan,gone)
                if not plan['remove_playlist'] and len(gone)==len(plan['rows']):
                    finish(store,plan)
                else:
                    save(store,plan)
                batch.log.info('Verified folder Collection removal: %d tracks • %s',action['count'],plan['folder'])
                return True,'',reserved
            if action['kind'] == 'playlist' and playlist_absent(batch,plan) and len(gone)==len(plan['rows']):
                finish(store,plan)
                batch.log.info('Verified deleted folder and playlist branch: %s (%d tracks)',plan['folder'],len(gone))
                store.activity('Verified folder removal',plan['folder'])
                return True,'',reserved
            if i < 11:
                batch.sleep(.5)
        retire(store,plan,gone)
        return True,'Folder removal unconfirmed • verifying on following cycles',reserved
    return False,note,reserved
