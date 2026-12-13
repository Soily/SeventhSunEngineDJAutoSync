"""Common setup helpers for the desktop and development install."""
import os
import sys
from dataclasses import asdict
from pathlib import Path

from .config import AppConfig
from .path_mapper import PathMapping


MAC_APPLICATIONS = Path('/Applications')


def application_exists(value):
    if not value:
        return False
    path = Path(value)
    if sys.platform == 'darwin' and path.suffix == '.app':
        return (path / 'Contents' / 'MacOS').is_dir()
    return path.is_file()


def discover_executable(environ):
    for key in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        base = environ.get(key)
        if base:
            for folder in (Path(base), Path(base) / 'Programs'):
                candidate = folder / 'Engine DJ' / 'Engine DJ.exe'
                if candidate.is_file():
                    return str(candidate)
    if sys.platform == 'darwin':
        for folder in (MAC_APPLICATIONS, Path.home() / 'Applications'):
            app = folder / 'Engine DJ.app'
            if application_exists(app):
                return str(app)
    return ''


def validate(data):
    cfg = AppConfig.from_dict(data)
    if not cfg.music_folders or not cfg.target_playlist.strip():
        raise ValueError('Enter a music source and target playlist.')
    for values in (cfg.music_folders, cfg.engine_databases):
        if len(set(map(key, values))) != len(values):
            raise ValueError('Remove duplicate folders or databases.')
    if key(cfg.inventory_database) in map(key, cfg.engine_databases):
        raise ValueError('AutoSync inventory must be separate from Engine DJ databases.')
    aliases = set()
    for entry in cfg.path_mappings:
        PathMapping(**entry)
        alias = key(entry['source'])
        if alias in aliases:
            raise ValueError('Each path alias must have one target.')
        aliases.add(alias)
    if not cfg.audio_extensions or any(not x.startswith('.') or len(x) < 2 for x in cfg.audio_extensions):
        raise ValueError('Use file extensions such as .mp3 or .wav.')
    return cfg


def key(path):
    return os.path.normcase(os.path.abspath(path))


def save_settings(path, original, cfg):
    from ..engine_import import atomic_json
    import sqlite3
    if key(path) == key(cfg.inventory_database):
        raise ValueError('Select a separate SQLite inventory.')
    inventory = Path(cfg.inventory_database)
    if inventory.is_dir():
        raise ValueError('Choose an inventory file, not a directory.')
    if inventory.is_file() and inventory.stat().st_size:
        # Never initialize an inventory inside an existing Engine collection.
        from contextlib import closing
        with closing(sqlite3.connect(inventory.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            tables = {r[0].lower() for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and ('music_files' not in tables or 'track' in tables):
                raise ValueError('Choose an AutoSync inventory or a new file.')
    if (path.read_bytes() if path.exists() else None) != original:
        raise ValueError('Configuration changed on disk. Reopen settings before saving.')
    atomic_json(path, asdict(cfg))
