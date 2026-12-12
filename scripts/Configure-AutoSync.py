"""Validate settings before installing the logon task; no password handling."""
import argparse
import importlib.util
import json
from pathlib import Path
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.engine_import import atomic_json

p = argparse.ArgumentParser()
p.add_argument('config', type=Path)
p.add_argument('--inventory-database')
a = p.parse_args()
cfg = AppConfig.load(a.config)
if not cfg.music_folders or not cfg.engine_databases or not cfg.target_playlist.strip():
    p.error('Configure music_folders, engine_databases and target_playlist first.')
if not all(importlib.util.find_spec(module) for module in ('PIL', 'pystray')):
    p.error('Install the application including tray dependencies first.')
if a.inventory_database is not None:
    if not a.inventory_database.strip():
        p.error('Inventory database path must not be empty.')
    data = json.loads(a.config.read_text(encoding='utf-8-sig'))
    data['inventory_database'] = a.inventory_database
    atomic_json(a.config, data)
print('Configuration validated.')
