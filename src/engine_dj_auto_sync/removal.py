"""Reconcile confirmed AutoSync ownership without writing Engine DJ databases."""
from contextlib import closing
from collections import Counter
import json
import ntpath
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from .core.config import source_databases
from .core.engine_library import EngineLibraryReader
from .engine_import import batch_lock, native_worker_environment
from .core.hierarchy import within
from .core.path_mapper import PosixPathMapper


def candidates(store, cfg, now=None):
    now = time.time() if now is None else now
    with closing(store._connect()) as db:
        rows = db.execute("""
            SELECT m.*, f.path, f.size, f.modified_ns, f.last_seen, a.track AS submitted
            FROM managed_tracks m JOIN music_files f USING(path_key)
            LEFT JOIN removal_attempt a ON a.uuid=m.database_uuid AND a.track=m.track_id
            WHERE m.missing_since IS NOT NULL AND f.status='removed'
            ORDER BY m.missing_since
        """).fetchall()
        matches = {}
        if rows and cfg.detect_moves:
            for path, size, stamp, since in db.execute(
                    "SELECT path,size,modified_ns,stable_since FROM music_files WHERE status!='removed'"):
                matches.setdefault((size, stamp), []).append((path, since))
    missing = Counter((r['size'], r['modified_ns']) for r in rows)
    for row in rows:
        possible = matches.get((row['size'], row['modified_ns']), [])
        if row['submitted'] is not None:
            reason = 'Awaiting verification'
        elif not cfg.remove_missing:
            reason = 'Removal disabled'
        elif possible:
            reason = 'Possible move → ' + (possible[0][0] if len(possible)==1 else 'multiple matches')
        elif now - row['missing_since'] < cfg.removal_delay_seconds:
            reason = 'Grace period'
        else:
            reason = ''
        if len(possible) == 1 and cfg.remove_missing and now - row['missing_since'] >= cfg.removal_delay_seconds:
            new, since = possible[0]
            same_scan = since == row['missing_since'] and missing[row['size'], row['modified_ns']] == 1
            row = dict(row, move_to=new, paired_scan=same_scan)
            # A recovered historical source was seen before the unique replacement.
            # It has independent deletion authority (verified scoped missing path),
            # so the first observed move need not have been journalled in one scan.
            if row['recovered_history'] and row['last_seen'] < since and missing[row['size'], row['modified_ns']] == 1:
                row['reviewed_history'] = True
        yield row, reason


def absent(cfg, row):
    owner = row['database_uuid']
    found = False
    for i, path in enumerate(source_databases(cfg.engine_databases, cfg.music_folders)):
        reader = EngineLibraryReader(path)
        with reader.connection() as db:
            uuid = reader._read_info(db).uuid.lower()
            if i == 0 and uuid != (row['primary_uuid'] or owner):
                return False
            if db.execute("SELECT 1 FROM PlaylistEntity WHERE trackId=? AND "
                          "(lower(databaseUuid)=? OR coalesce(databaseUuid,'')='')",
                          (row['track_id'], owner)).fetchone():
                return False
            if uuid == owner:
                if found or db.execute('SELECT 1 FROM Track WHERE id=?', (row['track_id'],)).fetchone():
                    return False
                found = True
    return found


def check_source(batch, row):
    root = row['source_root']
    path = Path(row['path'])
    if (root not in batch.roots or not within(batch.mapper.comparison_key(path), root, batch.mapper.paths.sep)
            or path.suffix.lower() not in {e.lower() for e in batch.cfg.audio_extensions}
            or (not batch.cfg.recursive and batch.mapper.comparison_key(path.parent) != root)):
        return 'Source scope changed'
    # A missing mount or inaccessible source must never count as a deletion.
    source = batch.cfg.music_folders[batch.roots.index(root)]
    with os.scandir(source) as entries:
        if next(entries, None) is None:
            return 'Empty source • check mount'
    try:
        path.lstat()
    except FileNotFoundError:
        return ''
    return 'Source present again'


def refresh_managed_scope(batch, store, now=None):
    """Register verified source/playlist identities, including earlier imports.

    Never infer authority from a title, Collection presence, or a foreign playlist.
    Historical recovery requires a previously stable inventory file, its exact
    old direct membership, an accessible source and present-day path absence.
    No Engine DJ database writes or native UI actions occur here.
    """
    if not batch.cfg.remove_missing:
        return 0
    now = time.time() if now is None else now
    with batch_lock(batch.state/'batch.lock'):
        if batch.request.exists() or batch.legacy_request.exists():
            return 0
        h = batch.hierarchy()
        if len(set(h.library_ids)) != len(h.library_ids):
            raise ValueError('Duplicate Engine database UUID.')
        registered = recovered = 0
        with closing(store._connect()) as db, db:
            managed = db.execute('SELECT path_key,database_uuid,track_id FROM managed_tracks').fetchall()
            known_paths = {r[0] for r in managed}
            known_ids = {(r[1], r[2]) for r in managed}
            known_ids.update((r[0],r[1]) for r in db.execute('SELECT uuid,track FROM move_cleanup UNION SELECT uuid,track FROM removal_attempt'))
            files = db.execute("SELECT * FROM music_files").fetchall()
            path_counts = Counter(batch.mapper.comparison_key(f['path']) for f in files)
            for f in files:
                if f['status'] not in ('ready', 'removed') or f['size'] <= 0:
                    continue
                if path_counts[batch.mapper.comparison_key(f['path'])] != 1:
                    continue
                if f['path_key'] in known_paths:
                    continue
                key = batch.mapper.comparison_key(f['path'])
                matches = h.index.get(key, [])
                if len(matches) != 1 or matches[0].size != f['size'] or matches[0].identity in known_ids:
                    continue
                identity = matches[0].identity
                historical = f['status'] == 'removed'
                if not historical:
                    row = h.rows.get(key)
                    if not row or not h.verified(row):
                        continue
                    root = row['root']
                else:
                    if f['last_seen'] - f['stable_since'] < batch.cfg.file_stability_seconds:
                        continue
                    root = next((r for r,_ in h.roots if r != key and within(key,r,batch.mapper.paths.sep)), None)
                    if root is None:
                        continue
                    paths = batch.mapper.paths
                    relative = paths.relpath(batch.mapper.map_path(f['path']), root)
                    parent = paths.dirname(relative)
                    destination = list(h.base[root]) + (parent.split(paths.sep) if parent else [])
                    playlist = h.resolve(destination)
                    if playlist is None or identity not in h.primary.memberships.get(playlist, set()):
                        continue
                    try:
                        if check_source(batch, dict(f, source_root=root)):
                            continue
                    except OSError:
                        continue
                db.execute("""INSERT INTO managed_tracks
                    (path_key,database_uuid,track_id,root_id,source_root,primary_uuid,missing_since,recovered_history)
                    VALUES (?,?,?,?,?,?,?,?)""", (f['path_key'], *identity, h.root, root,
                        h.primary.uuid.lower(), now if historical else None, int(historical)))
                known_paths.add(f['path_key'])
                known_ids.add(identity)
                registered += 1
                recovered += int(historical)
                if historical:
                    batch.log.info('Recovered previously scanned missing playlist record: %s', f['path'])
        if registered:
            batch.log.info('Verified sync scope: %d newly managed tracks (%d historical missing)', registered, recovered)
            store.activity('Verified sync scope', f'{registered} newly managed tracks; {recovered} historical missing')
        return registered


def native_remove(batch, row):
    batch.removal_preflight_safe = False
    if isinstance(batch.mapper, PosixPathMapper):
        from .macos.removal import remove
        return remove(batch, row)
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        return 'deferred'
    try:
        with batch_lock(Path(local)/'SeventhSunStudio'/'EngineDJAutoSync'/'native-desktop.lock'):
            if not batch.can_submit():
                return 'deferred'
            return invoke(batch, row)
    except OSError as exc:
        batch.log.warning('Desktop unavailable: %s', exc)
        return 'deferred'


def search_target(cfg, mapper, row=None, scope=None, *, rename=False):
    """Use the verified DB identity for removal. A probe picks a unique sample."""
    tracks = []
    for path in source_databases(cfg.engine_databases, cfg.music_folders):
        tracks.extend(EngineLibraryReader(path, mapper if isinstance(mapper, PosixPathMapper) else None).tracks())
    if scope is not None:
        tracks = [t for t in tracks if (t.database_uuid.lower(), t.id) in scope]
        if len(tracks) != len(scope):
            return None
    def normalized(text):
        return ' '.join(text.casefold().split())

    def displayed_title(track):
        title = track.title.strip()
        if not title and isinstance(mapper, PosixPathMapper):
            return track.filename.strip()
        return title

    titles = Counter(normalized(displayed_title(t)) for t in tracks)
    paths = Counter(mapper.comparison_key(t.resolved_path) for t in tracks)
    for t in tracks:
        if row is not None and (t.database_uuid.lower(), t.id) != (row['database_uuid'], row['track_id']):
            continue
        key = mapper.comparison_key(t.resolved_path)
        if row is not None and (key != mapper.comparison_key(row['path']) or t.size != row['size']):
            return None
        if rename:
            # The old title can be a prefix of the new title. Include the
            # extension and require an exclusive match within the old branch.
            name = ntpath.basename(row['path'])
            if (not scope or paths[key] != 1 or name.casefold() != t.filename.casefold()
                    or not name.isprintable() or not ntpath.splitext(name)[1]):
                return None
            if any(normalized(name) in normalized(field) for other in tracks if other is not t
                   for field in (other.title, other.filename, other.artist, other.resolved_path)):
                return None
            return dict(title=name, filename=t.filename, path=t.resolved_path)
        title = displayed_title(t)
        if (title and title.isprintable() and titles[normalized(title)] == 1 and paths[key] == 1
                and t.filename and (row is not None or t.available)):
            # Engine DJ can also return partial matches in other metadata fields.
            query = normalized(title)
            if any(query in normalized(field) for other in tracks if other is not t
                   for field in (other.title, other.filename, other.artist, other.resolved_path)):
                continue
            return dict(title=title, filename=t.filename, path=t.resolved_path)
    return None


def search_payload(target):
    import base64
    import json
    return base64.b64encode(json.dumps(target).encode()).decode('ascii')


def probe_payload():
    from .core.config import AppConfig
    from .core.path_mapper import PathMapper, PathMapping
    cfg = AppConfig.load(Path('config.json'))
    target = search_target(cfg, PathMapper([PathMapping(**m) for m in cfg.path_mappings]))
    if not target:
        raise ValueError('No unique sample track available.')
    print(search_payload(target))


def guarded_cleanup(command, batch, row, flags, *, group_validator=None, timeout=60):
    """Check the live databases again when the native menu or dialog is ready."""
    with tempfile.TemporaryDirectory() as directory:
        guard = Path(directory)
        command = command + ['-Guard', directory]
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr, \
                subprocess.Popen(command, stdout=stdout, stderr=stderr,
                                 creationflags=flags, env=native_worker_environment()) as process:
            # Folder/playlist navigation may need to traverse a large tree.
            # Its own finite search and stage-specific guards still apply.
            deadline = None if timeout is None else time.monotonic() + timeout
            try:
                while process.poll() is None:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command, timeout)
                    for stage in ('menu', 'dialog'):
                        approved = guard/(stage + '.ok')
                        denied = guard/(stage + '.stop')
                        if (guard/stage).exists() and not (approved.exists() or denied.exists()):
                            try:
                                validator = validate_direct_move if isinstance(row, dict) and row.get('direct_collection') else validate_cleanup
                                if group_validator is not None:
                                    group_validator()
                                else:
                                    validator(batch, row)
                                answer = 'ok'
                            except (OSError, ValueError) as exc:
                                batch.log.warning('Cleanup cancelled: %s', exc)
                                answer = 'stop'
                            # Publish the decision as an atomic directory entry.
                            # Windows readers never race an open rename/write handle.
                            (approved if answer == 'ok' else denied).mkdir()
                    time.sleep(.05)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
                stdout.seek(0)
                stderr.seek(0)
                out, err = stdout.read(), stderr.read()
            return subprocess.CompletedProcess(command, process.returncode, out, err)


def invoke(batch, row):
    if 'move_target' in row.keys():
        target = dict(row['move_target'])
    else:
        target = search_target(batch.cfg, batch.mapper, row)
    if 'cleanup' in row.keys():
        try:
            validate_cleanup(batch, row)
        except (ValueError, OSError) as exc:
            return 'deferred: ' + str(exc)
        if not target:
            path = batch.mapper.map_path(row['path'])
            target = dict(title=path, path=path, filename=ntpath.basename(path), require_path=True)
        target.update(replacement=row['move_to'], expected_size=row['size'],
                      expected_ticks=str(row['modified_ns'] // 100 + 116444736000000000))
    if 'direct_collection' in row.keys() and row['direct_collection']:
        try:
            validate_direct_move(batch, row)
        except (ValueError, OSError) as exc:
            return 'deferred: ' + str(exc)
        target.update(direct_collection=True, replacement=row['move_to'],
                      expected_size=row['size'],
                      expected_ticks=str(row['modified_ns'] // 100 + 116444736000000000))
    if not target or not batch.can_submit():
        batch.removal_preflight_safe = True
        batch.log.warning('No unique search target or desktop no longer idle.')
        return 'deferred'
    script = Path(__file__).parent/'windows'/'RemoveTrack.ps1'
    try:
        command = ['powershell.exe', '-NoProfile', '-STA', '-NonInteractive',
                                 '-ExecutionPolicy', 'Bypass', '-File', str(script),
                                 '-SourceRoot', batch.cfg.music_folders[batch.roots.index(row['source_root'])],
                                 '-Target', search_payload(target), '-TrackPath', row['path'],
                                 '-ModeFile', str(batch.state/'mode.json')]
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        if 'cleanup' in row.keys() or 'direct_collection' in row.keys():
            result = guarded_cleanup(command, batch, row, flags)
        else:
            result = subprocess.run(command, capture_output=True, timeout=60, creationflags=flags)
    except subprocess.TimeoutExpired:
        return 'unconfirmed'
    if result.returncode == 10:
        detail = result.stdout.decode('utf-8', 'replace').strip()
        batch.log.warning('Removal preflight: %s', detail)
        return 'deferred' + (': ' + detail.splitlines()[0][:180] if detail else '')
    if result.returncode:
        batch.log.warning('Unconfirmed native removal: %s', (result.stdout + result.stderr).decode('utf-8', 'replace'))
    return 'submitted' if result.returncode == 0 else 'unconfirmed'


def move_plan(batch, h, row):
    """Identify the old managed row after the replacement is proven."""
    old, new = row['path'], row['move_to']
    root = row['source_root']
    if root not in h.base:
        return 'Original source no longer configured'
    paths = batch.mapper.paths
    paired = row.get('paired_scan') or row.get('reviewed_history')
    if isinstance(batch.mapper, PosixPathMapper) and not paired:
        return 'Move not uniquely paired in the same scan'
    rename = paths.basename(old).casefold() != paths.basename(new).casefold()
    if rename and (not paired or
                   paths.splitext(old)[1].casefold() != paths.splitext(new)[1].casefold()):
        return 'Rename not uniquely paired in the same scan'
    target = h.rows.get(batch.mapper.comparison_key(new))
    if not target or target['root'] != root or target['size'] != row['size'] or not h.verified(target):
        return 'New direct playlist membership unverified'
    reason = check_source(batch, row)
    if reason:
        return reason
    info = os.stat(new)
    if (info.st_size, info.st_mtime_ns) != (row['size'], row['modified_ns']):
        return 'Destination size or timestamp changed'
    parent = paths.dirname(batch.mapper.map_path(old))
    relative = paths.relpath(parent, batch.mapper.map_path(batch.cfg.music_folders[batch.roots.index(root)]))
    destination = list(h.base[root]) + ([] if relative == '.' else relative.split(paths.sep))
    playlist = h.resolve(destination)
    if playlist is None:
        return 'Old playlist not found'
    if not rename and playlist == h.resolve(target['destination']):
        return 'Playlist unchanged'
    identity = (row['database_uuid'], row['track_id'])
    if h.index[target['key']][0].identity == identity:
        return 'Engine DJ reused the original track identity'
    members = h.primary.memberships.get(playlist, set())
    if identity not in members:
        return {'done': True, 'playlist_id': playlist}
    old_tracks = h.index.get(batch.mapper.comparison_key(old), [])
    if (len(old_tracks) != 1 or old_tracks[0].identity != identity
            or old_tracks[0].size != row['size']):
        return 'Old track identity or size mismatch'
    navigation = h.navigation(destination)
    node = navigation[-1]
    if node['name'].casefold() == 'collection':
        return 'Reserved Collection label'
    # Anchor at the closest unambiguous node. Walk every remaining level by
    # parent, direct indentation and exact name, never by global title alone.
    anchors = [i for i,n in enumerate(navigation) if n['unique'] and n['space_unique']]
    if not anchors:
        return 'No unique parent for ' + ' / '.join(n['name'] for n in navigation)
    navigation = [dict(n) for n in navigation[anchors[-1]:]]
    for parent_node, child in zip(navigation, navigation[1:]):
        key = ''.join(child['name'].split()).casefold()
        siblings = parent_node['children']
        if not key or sum(''.join(n.split()).casefold() == key for n in siblings) != 1:
            return 'Ambiguous siblings under ' + parent_node['name']
        child['unique'] = False
    navigation[-1]['children'] = []
    # A playlist search can include child playlists. Require a unique hit in that scope.
    ids = {playlist}
    todo = [playlist]
    while todo:
        for children in h.children[todo.pop()].values():
            for child in children:
                if child not in ids:
                    ids.add(child)
                    todo.append(child)
    scope = set().union(*(h.primary.memberships.get(pid, set()) for pid in ids))
    item = search_target(batch.cfg, batch.mapper, row, scope, rename=rename)
    if not item:
        return 'No unique search match in old playlist'
    return dict(item, playlist_id=playlist, navigation=navigation,
                move_to=new, move_size=row['size'], limit=len(h.tree)*2+50)


def replacement_intact(batch, row):
    """Verify the same replacement ID and destination after a native removal."""
    h = batch.hierarchy()
    if (h.library_ids != row['libraries'] or h.root != row['root_id']
            or h.primary.uuid.lower() != (row['primary_uuid'] or row['database_uuid'])):
        return False
    target = h.rows.get(batch.mapper.comparison_key(row['move_to']))
    if not target or target['size'] != row['size'] or not h.verified(target):
        return False
    matches = h.index.get(target['key'], [])
    return (len(matches) == 1 and list(matches[0].identity) == row['replacement']
            and ('destination_id' not in row or h.resolve(target['destination']) == row['destination_id']))


def validate_direct_move(batch, row, *, check_idle=True):
    """Revalidate the managed old identity and its verified replacement before removal."""
    h = batch.hierarchy()
    if (not batch.cfg.detect_moves or not batch.cfg.remove_missing
            or h.library_ids != row['libraries'] or h.root != row['root_id']
            or h.primary.uuid.lower() != (row['primary_uuid'] or row['database_uuid'])
            or move_plan(batch, h, row) != row['move_target']):
        raise ValueError('Move destination or original track changed.')
    target = h.rows[batch.mapper.comparison_key(row['move_to'])]
    replacement = h.index.get(target['key'], [])
    if len(replacement) != 1 or list(replacement[0].identity) != row['replacement']:
        raise ValueError('Replacement identity changed.')
    if check_idle and not batch.can_submit():
        raise ValueError('Automatic session paused.')


def reconcile_move(batch, store, row, h, deliver):
    identity = (row['database_uuid'], row['track_id'])
    plan = move_plan(batch, h, row)
    if isinstance(plan, str):
        batch.log.info('Move held: %s (%s)', plan, row['path'])
        return 'Possible move • ' + plan
    if not plan.get('done'):
        if row['submitted'] is not None:
            return 'Collection removal unconfirmed • review Engine DJ'
        if not batch.can_submit():
            return 'Waiting for desktop'
        with closing(store._connect()) as db, db:
            db.execute('INSERT INTO removal_attempt VALUES (?,?)', identity)
        action = 'Remove from Collection'
        target = h.rows[batch.mapper.comparison_key(row['move_to'])]
        request = dict(row, move_target=plan, direct_collection=True,
                       libraries=h.library_ids,
                       replacement=list(h.index[target['key']][0].identity))
        batch.log.info('Move: %s for %s (old playlist ID %s)', action, identity, plan['playlist_id'])
        result = deliver(batch, request)
        batch.log.info('%s %s (move): %s', action, result, row['path'])
        if result.startswith('deferred'):
            with closing(store._connect()) as db, db:
                db.execute('DELETE FROM removal_attempt WHERE uuid=? AND track=?', identity)
            return action + ' ' + result
        for _ in range(10):
            if absent(batch.cfg, row) and unreferenced(batch.cfg, identity):
                break
            time.sleep(.2)
        if not absent(batch.cfg, row) or not unreferenced(batch.cfg, identity):
            return 'Collection removal unconfirmed • review Engine DJ'
        fresh = batch.hierarchy()
        if fresh.primary.uuid != h.primary.uuid or fresh.root != h.root:
            return 'Target changed during Collection removal'
        checked = move_plan(batch, fresh, row)
        if isinstance(checked, str) or not checked.get('done') or checked['playlist_id'] != plan['playlist_id']:
            return 'Collection removal unconfirmed • review Engine DJ'
        new_target = fresh.rows.get(batch.mapper.comparison_key(row['move_to']))
        replacement = fresh.index.get(new_target['key'], []) if new_target else []
        if len(replacement) != 1 or list(replacement[0].identity) != request['replacement']:
            return 'Replacement identity changed during Collection removal'
    current = h if plan.get('done') else fresh
    # Recover earlier moves which only removed the old playlist link.
    evidence = cleanup_evidence(batch, current, row, allow_references=True)
    if not evidence and (not absent(batch.cfg, row) or not unreferenced(batch.cfg, identity)):
        return 'Collection removal unconfirmed • review Engine DJ'
    # The original playlist link is now verified absent. A legacy
    # unconfirmed move may have removed only that link. Transfer the
    # verified surviving identity to the Collection cleanup journal
    # instead of replaying the old playlist action or blocking forever.
    if evidence and row['submitted'] is not None:
        batch.log.info('Recovering incomplete move as Collection cleanup: %s', row['path'])
    with closing(store._connect()) as db, db:
        if evidence:
            enqueue_cleanup(db, evidence)
        db.execute('DELETE FROM removal_attempt WHERE uuid=? AND track=?', identity)
        db.execute('DELETE FROM managed_tracks WHERE database_uuid=? AND track_id=?', identity)
    if evidence:
        store.activity('Verified playlist move', row['move_to'])
        batch.log.info('Verified move; old Collection record queued for cleanup: %s', row['path'])
    else:
        store.activity('Verified collection move', row['move_to'])
        batch.log.info('Verified Collection move: %s -> %s', row['path'], row['move_to'])
    return ''


def reconcile(batch, store, deliver=native_remove, *, group_deliver=None):
    cfg = batch.cfg
    if not cfg.remove_missing or not batch.can_submit():
        return ''
    with batch_lock(batch.state/'batch.lock'):
        if batch.request.exists() or batch.legacy_request.exists():
            return 'Pending import verification'
        note = ''
        h = None
        pending = list(candidates(store, cfg))
        reserved = set()
        if deliver is native_remove or group_deliver is not None:
            from .folder_removal import reconcile_folders, native_deliver
            attempted, note, reserved = reconcile_folders(batch, store, pending, group_deliver or native_deliver)
            if attempted:
                return note
        for row, reason in pending:
            if (row['database_uuid'], row['track_id']) in reserved:
                continue
            if not batch.can_submit():
                return 'Waiting for an idle automatic session'
            if reason and row['submitted'] is None and 'move_to' not in row.keys():
                note = reason
                continue
            if h is None:
                h = batch.hierarchy()
            identity = (row['database_uuid'], row['track_id'])
            if h.primary.uuid.lower() != (row['primary_uuid'] or identity[0]) or h.root != row['root_id']:
                note = 'Different target library or playlist'
                continue
            if 'move_to' in row.keys():
                note = reconcile_move(batch, store, row, h, deliver)
                if note and note.startswith('Possible move'):
                    continue
                return note
            if not absent(cfg, row):
                if row['submitted'] is not None:
                    return 'Removal unconfirmed • review Engine DJ'
                matches = h.index.get(batch.mapper.comparison_key(row['path']), [])
                if (len(matches) != 1 or matches[0].identity != identity
                        or matches[0].size != row['size'] or identity not in h.primary.members):
                    note = 'Track identity or membership changed'
                    continue
                note = check_source(batch, row)
                if note:
                    continue
                if not batch.can_submit():
                    return 'Waiting for desktop'
                with closing(store._connect()) as db, db:
                    db.execute('INSERT INTO removal_attempt VALUES (?,?)', identity)
                result = deliver(batch, row)
                store.activity('Removal', f"{result} • {row['path']}")
                batch.log.info('Collection removal %s: %s', result, row['path'])
                if result.startswith('deferred'):
                    with closing(store._connect()) as db, db:
                        db.execute('DELETE FROM removal_attempt WHERE uuid=? AND track=?', identity)
                    note = 'Removal ' + result if ':' in result else 'Removal deferred • check Engine DJ and log'
                    if getattr(batch, 'removal_preflight_safe', False) and not getattr(batch, 'removal_hold', None):
                        continue
                    return note
                if result == 'submitted':
                    # Engine DJ commits Track and PlaylistEntity changes asynchronously.
                    for _ in range(8):
                        if absent(cfg, row):
                            break
                        time.sleep(.25)
                if not absent(cfg, row):
                    return 'Removal unconfirmed • review Engine DJ'
            with closing(store._connect()) as db, db:
                db.execute('DELETE FROM removal_attempt WHERE uuid=? AND track=?', identity)
                db.execute('DELETE FROM managed_tracks WHERE database_uuid=? AND track_id=?', identity)
            store.activity('Verified absent', row['path'])
            batch.log.info('Verified collection absence: %s', row['path'])
            return ''
        if cfg.detect_moves and store.cleanup_pending():
            return cleanup_moves(batch, store, deliver) or note
        return note


def unreferenced(cfg, identity):
    # Hierarchy.memberships covers only the configured subtree.
    for path in source_databases(cfg.engine_databases, cfg.music_folders):
        with EngineLibraryReader(path).connection() as db:
            if db.execute("""SELECT 1 FROM PlaylistEntity WHERE trackId=?
                    AND (lower(databaseUuid)=? OR coalesce(databaseUuid,'')='') LIMIT 1""",
                          (identity[1], identity[0])).fetchone():
                return False
    return True


def cleanup_evidence(batch, h, row, *, allow_references=False):
    identity = (row['database_uuid'], row['track_id'])
    old = h.index.get(batch.mapper.comparison_key(row['path']), [])
    if (len(old) != 1 or old[0].identity != identity or old[0].size != row['size']
            or (not allow_references and not unreferenced(batch.cfg, identity))):
        return None
    target = h.rows[batch.mapper.comparison_key(row['move_to'])]
    evidence = dict(row, cleanup=True, libraries=h.library_ids,
                    replacement=list(h.index[target['key']][0].identity),
                    destination_id=h.resolve(target['destination']))
    if allow_references:
        evidence['all_references'] = True
    return evidence


def enqueue_cleanup(db, row):
    db.execute('INSERT OR IGNORE INTO move_cleanup(uuid,track,evidence) VALUES (?,?,?)',
               (row['database_uuid'], row['track_id'], json.dumps(row)))


def validate_cleanup(batch, row, *, check_idle=True):
    h = batch.hierarchy()
    if (not batch.cfg.remove_missing or not batch.cfg.detect_moves
            or h.library_ids != row['libraries'] or h.root != row['root_id']
            or h.primary.uuid != (row['primary_uuid'] or row['database_uuid'])):
        raise ValueError('Library, target or settings changed.')
    plan = move_plan(batch, h, row)
    if not isinstance(plan, dict) or not plan.get('done'):
        raise ValueError('Move no longer verified.')
    if cleanup_evidence(batch, h, row, allow_references=row.get('all_references', False)) != row:
        raise ValueError('Track identity or playlist references changed.')
    with closing(sqlite3.connect(Path(batch.inventory).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('SELECT 1 FROM managed_tracks WHERE database_uuid=? AND track_id=?',
                      (row['database_uuid'], row['track_id'])).fetchone():
            raise ValueError('Old identity is under management again.')
    # Windows-generated input itself resets the idle timer. PowerShell checks
    # the current mode file, foreground window and selection at the click.
    if check_idle and not batch.can_submit():
        raise ValueError('Automatic session paused.')


def cleanup_moves(batch, store, deliver):
    with closing(store._connect()) as db:
        pending = db.execute('SELECT * FROM move_cleanup ORDER BY rowid').fetchall()
    note = ''
    for record in pending:
        row = json.loads(record['evidence'])
        identity = (record['uuid'], record['track'])
        if not absent(batch.cfg, row):
            if record['submitted']:
                note = 'Collection cleanup unconfirmed • review Engine DJ'
                continue
            try:
                validate_cleanup(batch, row)
            except (ValueError, OSError) as exc:
                note = 'Collection cleanup held • ' + str(exc)
                continue
            with closing(store._connect()) as db, db:
                db.execute('UPDATE move_cleanup SET submitted=1 WHERE uuid=? AND track=?', identity)
            result = deliver(batch, row)
            if result == 'verified-group':
                return ''
            store.activity('Move cleanup', result + ' • ' + row['path'])
            if result.startswith('deferred'):
                with closing(store._connect()) as db, db:
                    db.execute('UPDATE move_cleanup SET submitted=0 WHERE uuid=? AND track=?', identity)
                return 'Collection cleanup ' + result
            if not absent(batch.cfg, row):
                return 'Collection cleanup unconfirmed • review Engine DJ'
        if not unreferenced(batch.cfg, identity):
            return 'Collection cleanup • playlist references remain'
        if not replacement_intact(batch, row):
            return 'Collection cleanup unconfirmed • replacement changed'
        with closing(store._connect()) as db, db:
            db.execute('DELETE FROM move_cleanup WHERE uuid=? AND track=?', identity)
        store.activity('Verified move cleanup', row['path'])
        batch.log.info('Verified old Collection record absent: %s', row['path'])
        return ''
    return note
