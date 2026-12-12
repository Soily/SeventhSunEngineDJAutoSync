import argparse
import json
import os
from pathlib import Path

from .core.config import AppConfig
from .core.logging_setup import setup_logging
from .sync_service import MODES, RuntimeState, SyncService


def main(command, argv=None):
    p = argparse.ArgumentParser(prog=f'sss-engine-dj-sync {command}')
    p.add_argument('--config', type=Path, default=Path('config.json'))
    p.add_argument('--database', type=Path)
    if command == 'sync-mode':
        p.add_argument('mode', choices=MODES)
    args = p.parse_args(argv)
    logger = setup_logging(Path('logs')) if command == 'tray' else None
    try:
        cfg = AppConfig.load(args.config)
        database = args.database or Path(cfg.inventory_database)
        runtime = RuntimeState(database, cfg.startup_mode)
        if command == 'sync-mode':
            runtime.set_mode(args.mode)
            print(f'Mode requested: {args.mode}. If importing, wait for current delivery to finish.')
        elif command == 'sync-status':
            print(json.dumps({'requested_mode': runtime.mode(), **runtime.status()}, indent=2, ensure_ascii=False))
        else:
            if os.name != 'nt':
                raise ValueError('The system tray requires Windows.')
            if not cfg.music_folders:
                raise ValueError('Configure music_folders before starting AutoSync.')
            from .gui.tray import run_tray
            return run_tray(SyncService(cfg, database, logger), args.config.resolve())
        return 0
    except Exception as error:
        if logger:
            logger.exception('AutoSync startup failed: %s', error)
        else:
            print(f'AutoSync: {error}')
        return 1
