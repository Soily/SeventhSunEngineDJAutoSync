import argparse
from pathlib import Path

from . import __version__
from .core.config import AppConfig
from .core.logging_setup import setup_logging
from .core.nas_scanner import MusicScanner


def main(argv: list[str] | None = None) -> int:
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

    logger = setup_logging(Path("logs"))

    try:
        config = AppConfig.load(args.config)
    except (OSError, ValueError, TypeError) as error:
        logger.error("Configuration error: %s", error)
        return 1

    if not config.music_folders:
        logger.error("No music folders configured.")
        return 1

    logger.info("Seventh Sun Engine DJ Auto Sync v%s", __version__)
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
