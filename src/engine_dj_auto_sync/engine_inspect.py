import argparse
import json
import sqlite3
import sys
from pathlib import Path
from .core.engine_library import EngineLibraryReader
from .core.path_mapper import PathMapper, PathMapping


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read-only Engine DJ inspection')
    parser.add_argument('--config', type=Path, default=Path('config.json'))
    parser.add_argument('--engine-db', type=Path, action='append')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--playlist')
    selection.add_argument('--target-playlist', action='store_true', help='Inspect the configured target playlist')
    parser.add_argument('--library-directory')
    parser.add_argument('--list-playlists', action='store_true')
    args = parser.parse_args(argv)
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig')) if args.config.exists() else {}
        if args.target_playlist:
            args.playlist = config.get('target_playlist')
            if not args.playlist:
                raise ValueError('Configure target_playlist to inspect the target.')
        mapper = PathMapper([PathMapping(**m) for m in config.get('path_mappings', [])])
        paths = args.engine_db or [Path(p) for p in config.get('engine_databases', [])]
        if not paths:
            raise ValueError('Specify --engine-db or configure engine_databases on this computer.')
        if args.library_directory and len(paths) != 1:
            raise ValueError('--library-directory requires one database.')
        for path in paths:
            reader = EngineLibraryReader(path, mapper, args.library_directory)
            info = reader.information()
            stats = reader.statistics()
            print('========== ENGINE DJ DATABASE ==========')
            print(f'Database: {info.path}\nUUID: {info.uuid}\nSchema: {info.schema_version}')
            for k, v in stats.items():
                print(f'{k.capitalize()}: {v}')
            if args.playlist or args.list_playlists:
                print('\n========== PLAYLISTS ==========')
                found = False
                for p in reader.playlists():
                    if args.playlist and p.title.casefold() != args.playlist.casefold():
                        continue
                    found = True
                    print(f'{p.id} | {p.title} | Parent: {p.parent_id}')
                    if args.playlist:
                        print(f'Unique members: {len(reader.playlist_members(p.id))}')
                if not found:
                    print('No matching playlist.')
            print('\n========== TRACK SAMPLES ==========')
            for track in reader.tracks()[:5]:
                print(track.stored_path if sys.platform == 'darwin' else track.resolved_path)
        return 0
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        print(f'Engine DJ inspection failed: {error}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
