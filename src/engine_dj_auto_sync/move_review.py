"""Review an explicit historical path chain, oldest first. Never drive Engine DJ here."""
import argparse
from contextlib import closing
import logging
from pathlib import Path

from .core.config import AppConfig
from .engine_import import batch_lock
from .removal import cleanup_evidence, enqueue_cleanup, move_plan
from .sync_service import SyncService


def review(batch, store, paths, queue=False):
    h = batch.hierarchy()
    keys = [store.path_key(p) for p in paths]
    if len(set(keys)) != len(keys) or len(keys) < 2:
        raise ValueError('Specify distinct paths ending with the current file.')
    with closing(store._connect()) as db, db:
        files = [db.execute('SELECT * FROM music_files WHERE path_key=?', (k,)).fetchone()
                 for k in keys]
        if not all(files) or any(f['status'] != 'removed' for f in files[:-1]):
            raise ValueError('Expected previously scanned, missing old paths.')
        new = files[-1]
        if len({(f['size'], f['modified_ns']) for f in files}) != 1:
            raise ValueError('Size or timestamp mismatch.')
        target = h.rows.get(batch.mapper.comparison_key(new['path']))
        if not target or not h.verified(target):
            raise ValueError('Current direct membership unverified.')
        replacement = h.index[target['key']][0].identity
        if not db.execute("""SELECT 1 FROM managed_tracks WHERE path_key=? AND database_uuid=?
                AND track_id=? AND root_id=? AND source_root=? AND missing_since IS NULL
                AND primary_uuid=?""", (keys[-1], *replacement, h.root, target['root'], h.primary.uuid)).fetchone():
            raise ValueError('Current track is not managed in this library.')
        print('Current:', replacement, new['path'])
        previous = 0
        for old, following in zip(files, files[1:]):
            events = db.execute("""SELECT at FROM activity WHERE operation='Verified playlist move'
                AND detail=? AND at>=? AND at>=? ORDER BY at""",
                                (following['path'], following['stable_since'], previous)).fetchall()
            if len(events) != 1 or old['last_seen'] > following['stable_since']:
                raise ValueError('Missing or ambiguous verified move history.')
            previous = events[0][0]
            tracks = h.index.get(batch.mapper.comparison_key(old['path']), [])
            if len(tracks) != 1:
                raise ValueError('Expected one old track at ' + old['path'])
            owner, track = tracks[0].identity
            if db.execute("""SELECT 1 FROM managed_tracks WHERE database_uuid=? AND track_id=?
                    UNION ALL SELECT 1 FROM removal_attempt WHERE uuid=? AND track=?""",
                          (owner, track, owner, track)).fetchone():
                raise ValueError('Track already under active management.')
            row = dict(path=old['path'], size=old['size'], modified_ns=old['modified_ns'],
                       database_uuid=owner, track_id=track, primary_uuid=h.primary.uuid,
                       root_id=h.root, source_root=target['root'], move_to=new['path'],
                       reviewed_history=True)
            plan = move_plan(batch, h, row)
            if not isinstance(plan, dict) or not plan.get('done'):
                raise ValueError('Old playlist still linked or move unverified: ' + old['path'])
            evidence = cleanup_evidence(batch, h, row)
            if not evidence:
                raise ValueError('Protected playlist reference or identity mismatch: ' + old['path'])
            print('Unlinked:', (owner, track), old['path'])
            if queue:
                enqueue_cleanup(db, evidence)
    print('Queued for Automatic Sync.' if queue else 'Review only. No removal queued.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--queue', action='store_true', help='Confirm these former paths for cleanup')
    args = parser.parse_args()
    cfg = AppConfig.load(Path('config.json'))
    database = Path(cfg.inventory_database)
    if not database.is_file():
        parser.error('Run from the configured project directory.')
    service = SyncService(cfg, database, logging.getLogger())
    batch = service.native_batch()
    try:
        with batch_lock(batch.state/'batch.lock'):
            if batch.request.exists() or batch.legacy_request.exists():
                parser.error('Pending import verification.')
            if args.queue and service.runtime.mode() != 'performance':
                parser.error('Select Performance Mode before queuing historical records.')
            review(batch, service.monitor.store, [p.absolute() for p in args.paths], args.queue)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
