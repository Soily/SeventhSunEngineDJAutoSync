"""CLI for a dry-run comparison, with optional advisory JSON report."""
import argparse
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from .core.config import source_databases
from .core.library_compare import compare, read_engine, read_inventory
from .core.path_mapper import PathMapper, PathMapping


def main(argv=None):
    p = argparse.ArgumentParser(description='Read-only NAS / Engine DJ library comparison')
    p.add_argument('--config',type=Path,default=Path('config.json'))
    p.add_argument('--database',type=Path)
    p.add_argument('--engine-db',type=Path,action='append')
    p.add_argument('--playlist')
    p.add_argument('--playlist-id',type=int)
    p.add_argument('--queue',type=Path)
    p.add_argument("--hierarchy", action="store_true", help="Show planned directory and exact playlist membership repairs")
    args = p.parse_args(argv)
    try:
        cfg = json.loads(args.config.read_text(encoding='utf-8-sig'))
        args.database = args.database or Path(cfg.get('inventory_database','data/library.db'))
        mapper = PathMapper([PathMapping(**m) for m in cfg.get('path_mappings',[])])
        paths = args.engine_db or [Path(p) for p in source_databases(cfg.get('engine_databases',[]), cfg.get('music_folders',[]))]
        if not paths: raise ValueError('Configure engine_databases (primary database first).')
        playlist = args.playlist or cfg.get('target_playlist','NAS Music')
        if args.queue and args.queue.resolve() in {p.resolve() for p in [args.config,args.database,*paths]}:
            raise ValueError('Queue output cannot overwrite an input file.')
        inventory = read_inventory(args.database)
        # Only the primary owns playlist selection; other drives supply tracks.
        target_id = args.playlist_id
        if target_id is None and not args.playlist and not args.engine_db:
            target_id = cfg.get('target_playlist_id')
        snapshots = [read_engine(path, mapper, playlist if i == 0 else '', target_id if i == 0 else -1)
                     for i, path in enumerate(paths)]
        if target_id is not None and not (args.playlist_id or args.engine_db or args.playlist):
            from .core.config import AppConfig
            from .engine_import import check_target
            check_target(AppConfig.from_dict(cfg), snapshots[0])
        counts, queue = compare(inventory,snapshots,mapper,cfg.get('music_folders',[]))
        print('========== LIBRARY COMPARISON (DRY RUN) ==========')
        print(f'Inventory: {args.database}\nTarget playlist: {playlist}')
        for path,snap in zip(paths,snapshots): print(f'Engine DB: {path} | {snap.uuid} | {len(snap.tracks)} local path records')
        for key,value in counts.items(): print(f'{key.replace("_"," ").capitalize()}: {value}')
        print(f'Queue candidates: {len(queue)}')
        print('Advisory only: initial import may be running; recheck before any future import.')
        if args.hierarchy or (not args.engine_db and not args.playlist and args.playlist_id is None and cfg.get('music_folders')):
            from .core.config import AppConfig
            from .core.hierarchy import Hierarchy
            from .core.playlist_names import read_bindings
            h = Hierarchy(AppConfig(**cfg),mapper,inventory,snapshots,
                          read_bindings(args.database,snapshots[0].uuid,snapshots[0].playlist_ids[0]))
            hc, actions = h.plan()
            print('========== HIERARCHY (DIRECT MEMBERSHIP) ==========')
            for k,v in hc.items(): print(f'{k.replace("_"," ").capitalize()}: {v}')
            print(f'Planned native deliveries: {len(actions)}')
            if args.hierarchy:
                for a in actions:
                    print(f'{a["kind"]}: {a["path"]} -> '+ ' / '.join(n['name'] for n in a['navigation']))
        if args.queue:
            report=dict(created_utc=datetime.now(timezone.utc).isoformat(),dry_run=True,inventory=str(args.database),playlist=playlist,playlist_id=snapshots[0].playlist_ids[0],counts=counts,candidates=queue)
            args.queue.parent.mkdir(parents=True,exist_ok=True)
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=args.queue.parent,delete=False) as f:
                    tmp=Path(f.name); json.dump(report,f,ensure_ascii=False,indent=2); f.write('\n')
                os.replace(tmp,args.queue)
            finally:
                if tmp and tmp.exists(): tmp.unlink()
            print(f'Advisory report: {args.queue}')
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as e:
        print(f'Comparison failed: {e}. No new report produced; any previous report is stale.')
        return 1


if __name__=='__main__': raise SystemExit(main())
