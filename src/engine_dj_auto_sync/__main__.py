import argparse
from pathlib import Path

from . import __version__
from .core.config import AppConfig
from .core.logging_setup import setup_logging
from .core.nas_scanner import MusicScanner
from .core.library_store import LibraryStore
from .core.music_monitor import MusicMonitor


def main(argv: list[str] | None = None) -> int:
    # Dev03c engine inspection dispatch
    import sys as _sys
    _args = list(_sys.argv[1:] if argv is None else argv)
    # Skip values of existing global options while finding the command.
    _i = 0
    while _i < len(_args) and _args[_i].startswith("--"):
        if _args[_i] in ("--config", "--database"):
            _i += 2
        elif _args[_i].startswith(("--config=", "--database=")):
            _i += 1
        else:
            break
    if _i < len(_args) and _args[_i] == "engine-import":
        from .engine_import import main as _import
        return _import(_args[:_i] + _args[_i+1:])
    if _i < len(_args) and _args[_i] in ("gui", "tray", "sync-mode", "sync-status"):
        from .sync_cli import main as _sync
        return _sync(_args[_i], _args[:_i] + _args[_i+1:])
    # Dev03d dry-run comparison dispatch
    if _i < len(_args) and _args[_i] == "engine-compare":
        from .engine_compare import main as _compare
        return _compare(_args[:_i] + _args[_i+1:])
    # Dev03d comparison help
    if _args in ([], ["--help"], ["-h"]):
        print("Additional commands: gui, tray, sync-mode, sync-status (use --help)")
        print("Additional command: engine-import (native import batch; use engine-import --help)")
        print("Additional command: engine-compare (read-only library comparison; use engine-compare --help)")
    if _i < len(_args) and _args[_i] == "engine-inspect":
        from .engine_inspect import main as _inspect
        _prefix = _args[:_i]
        # The inventory database is not used by the Engine DJ reader.
        _forward = []
        while _prefix:
            _option = _prefix.pop(0)
            if _option == "--database":
                _prefix.pop(0)
            elif not _option.startswith("--database="):
                _forward.append(_option)
                if _option == "--config":
                    _forward.append(_prefix.pop(0))
        return _inspect(_forward + _args[_i+1:])
    parser = argparse.ArgumentParser(
        prog="sss-engine-dj-sync",
        description="Seventh Sun Engine DJ Auto Sync"
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}"
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.json")
    )

    parser.add_argument(
        "--database",
        type=Path,
        default=None
    )

    commands = parser.add_subparsers(dest="command")

    init_parser = commands.add_parser(
        "init-config",
        help="Create a local configuration file."
    )

    init_parser.add_argument(
        "--folder",
        action="append",
        default=[]
    )

    init_parser.add_argument(
        "--playlist",
        default="NAS Music"
    )

    commands.add_parser(
        "scan",
        help="Scan configured music folders without importing."
    )

    watch_parser = commands.add_parser(
        "watch",
        help="Monitor music folders for changes."
    )

    watch_parser.add_argument(
        "--once",
        action="store_true",
        help="Perform one monitoring scan."
    )

    watch_parser.add_argument("--scan-only", action="store_true", help="Monitor files without native imports.")

    commands.add_parser(
        "status",
        help="Show the persistent music library status."
    )

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "init-config":
        if args.config.exists():
            print(f"Configuration already exists: {args.config}")
            return 1

        config = AppConfig(
            music_folders=args.folder,
            target_playlist=args.playlist
        )
        config.save(args.config)

        print(f"Configuration created: {args.config}")
        return 0

    if args.command == "status":
        if args.database is None:
            try:
                args.database = Path(AppConfig.load(args.config).inventory_database) if args.config.exists() else Path("data/library.db")
            except (OSError, ValueError, TypeError) as error:
                print(f"Configuration error: {error}"); return 1
        store = LibraryStore(args.database)
        status = store.status()

        print("========== LIBRARY STATUS ==========")
        print(f"Active files:  {status['active']}")
        print(f"Pending files: {status['pending']}")
        print(f"Ready files:   {status['ready']}")
        print(f"Removed files: {status['removed']}")
        print(f"Total records: {status['total']}")

        return 0

    logger = setup_logging(Path("logs"))

    try:
        config = AppConfig.load(args.config)
    except (OSError, ValueError, TypeError) as error:
        logger.error("Configuration error: %s", error)
        return 1

    if args.database is None:
        args.database = Path(config.inventory_database)

    if not config.music_folders:
        logger.error("No music folders configured.")
        return 1

    logger.info("Seventh Sun Engine DJ Auto Sync v%s", __version__)
    if args.command == "watch":
        store = LibraryStore(args.database)
        monitor = MusicMonitor(config, store, logger)

        if args.once:
            changes = monitor.scan_once()
            return 1 if changes.skipped else 0

        if args.scan_only:
            monitor.run()
        else:
            from .sync_service import SyncService
            from .controller import controller_lease
            try:
                with controller_lease():
                    SyncService(config, args.database, logger, monitor=monitor).run()
            except OSError as error:
                logger.error("Cannot start AutoSync: %s", error)
                return 1
        return 0

    logger.info("Starting music folder scan.")

    for folder in config.music_folders:
        logger.info("Source: %s", folder)

    result = MusicScanner(config).scan()

    logger.info("========== SCAN SUMMARY ==========")
    logger.info("Directories: %d", result.scanned_directories)
    logger.info("Music files: %d", result.total_files)
    logger.info(
        "Total size: %.2f GiB",
        result.total_size / (1024 ** 3)
    )
    logger.info("Errors: %d", len(result.errors))

    for error in result.errors:
        logger.error("%s", error)

    logger.info("Scan finished. No files imported or modified.")

    return 0 if result.successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
