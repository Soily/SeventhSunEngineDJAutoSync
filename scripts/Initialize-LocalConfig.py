"""First-run configuration only; never change an existing local config."""
import argparse
import json
import os
from pathlib import Path

from engine_dj_auto_sync.core.config import AppConfig


def discover_executable(environ):
    for key in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        base = environ.get(key)
        if not base:
            continue
        for folder in (Path(base), Path(base) / 'Programs'):
            candidate = folder / 'Engine DJ' / 'Engine DJ.exe'
            if candidate.is_file():
                return str(candidate)
    return ''


def initialize(path, music_directory, environ=None, ask=input):
    if path.exists():
        print('Existing config.json preserved.')
        return False
    cfg = AppConfig()
    cfg.engine_executable = discover_executable(os.environ if environ is None else environ)
    detected = music_directory / 'Engine Library' / 'Database2' / 'm.db'
    print('First-run setup. Enter local settings only; no passwords are needed.')
    print('Enter a music folder per line (local path or UNC). Blank finishes the list.')
    while True:
        folder = ask('Music folder: ').strip().strip('"')
        if not folder:
            break
        cfg.music_folders.append(folder)
    cfg.target_playlist = ask('Existing Engine DJ target playlist [NAS Music]: ').strip() or cfg.target_playlist
    default_db = str(detected) if detected.is_file() else ''
    primary = ask(f'Primary Engine DJ m.db path [{default_db or "not detected"}]: ').strip().strip('"') or default_db
    if primary:
        cfg.engine_databases.append(primary)
        while True:
            extra = ask('Additional Engine DJ m.db path (blank to finish): ').strip().strip('"')
            if not extra:
                break
            cfg.engine_databases.append(extra)
    if not cfg.engine_executable:
        cfg.engine_executable = ask('Engine DJ.exe path (blank for manual startup): ').strip().strip('"')
    from dataclasses import asdict
    # Exclusive creation protects an existing config even if another setup runs concurrently.
    with path.open('x', encoding='utf-8') as file:
        json.dump(asdict(cfg), file, indent=4)
        file.write('\n')
    print('Created local config.json. Edit it for path aliases or advanced settings.')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('config.json'))
    parser.add_argument('--music-directory', type=Path, required=True)
    args = parser.parse_args()
    initialize(args.config, args.music_directory)


if __name__ == '__main__':
    main()
