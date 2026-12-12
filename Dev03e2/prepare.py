"""Prepare or verify one native import request; never write Engine DJ databases."""
import argparse
import json
import ntpath
import subprocess
import sys
from pathlib import Path

REQUEST = Path('data/import-probe-request.json')
QUEUE = Path('data/import-queue.json')

def key(path):
    return ntpath.normcase(ntpath.normpath(path))

def choose(report, config, requested=None):
    if report.get('dry_run') is not True or report.get('playlist') != config.get('target_playlist'):
        raise ValueError('Unexpected comparison report or playlist')
    for item in report['candidates']:
        if item['action'] != 'IMPORT_CANDIDATE' or (requested and key(item['path']) != key(requested)):
            continue
        path = ntpath.normpath(item['path'])
        for mapping in config.get('path_mappings', []):
            source, target = map(ntpath.normpath, (mapping['source'], mapping['target']))
            if key(source) != key(r'C:\NAS-Music'):
                continue
            if key(path).startswith(key(target.rstrip('\\') + '\\')) and key(path) != key(target):
                # Preserve a component boundary (normpath strips trailing slash).
                if not key(path).startswith(key(target).rstrip('\\') + '\\'):
                    continue
                relative = path[len(target.rstrip('\\')) + 1:]
                return {'path': path, 'music_file': ntpath.join(source, relative),
                        'size': int(item['size']), 'playlist': report['playlist']}
        raise ValueError('No matching C:\\NAS-Music path mapping')
    raise ValueError('No missing tracks available for requested path')

def verified(item, inventory, snapshots, mapper):
    """Require exact ready inventory file and unique available track in root playlist."""
    k = mapper.comparison_key(item['path'])
    rows = [r for r in inventory if mapper.comparison_key(r[0]) == k]
    if len(rows) != 1 or rows[0][1:] != (item['size'], 'ready'):
        return False
    matches = [t for s in snapshots for t in s.tracks if t.path == k]
    return bool(snapshots and snapshots[0].playlist_ids and len(matches) == 1
                and matches[0].available and matches[0].size == item['size']
                and matches[0].identity in snapshots[0].direct_members)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--database', default='data/compare-library.db')
    p.add_argument('--verify', action='store_true')
    args = p.parse_args()
    cfg = json.loads(Path('config.json').read_text(encoding='utf-8-sig'))
    old = json.loads(REQUEST.read_text(encoding='utf-8-sig')) if REQUEST.exists() else None
    if args.verify:
        if not old:
            raise ValueError('No request to verify')
        if old['playlist'] != cfg['target_playlist']:
            raise ValueError('Request playlist changed')
        from engine_dj_auto_sync.core.library_compare import read_engine, read_inventory
        from engine_dj_auto_sync.core.path_mapper import PathMapper, PathMapping
        mapper = PathMapper([PathMapping(**m) for m in cfg['path_mappings']])
        snapshots = [read_engine(Path(path), mapper, old['playlist'] if i == 0 else '', None if i == 0 else -1)
                     for i, path in enumerate(cfg['engine_databases'])]
        if not verified(old, read_inventory(args.database), snapshots, mapper):
            print('Not verified; request retained.'); return 3
        REQUEST.unlink()
        print('Verified exact track and root playlist membership:', old['path']); return 0
    subprocess.run([sys.executable, '-m', 'engine_dj_auto_sync', 'engine-compare',
                    '--database', args.database, '--queue', str(QUEUE)], check=True)
    item = choose(json.loads(QUEUE.read_text(encoding='utf-8-sig')), cfg, old['path'] if old else None)
    if old and item != old:
        raise ValueError('Existing request changed; retained for inspection')
    tmp = REQUEST.with_suffix('.tmp')
    tmp.write_text(json.dumps(item, ensure_ascii=False), encoding='utf-8')
    tmp.replace(REQUEST)
    print('Prepared:', item['music_file'], '\nTarget playlist:', item['playlist'])
    return 0

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print('Import preparation/verification failed:', exc, file=sys.stderr)
        raise SystemExit(1)
