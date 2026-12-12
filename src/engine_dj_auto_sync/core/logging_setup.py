import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup_logging(log_directory: Path) -> logging.Logger:
    log_directory = log_directory.resolve()
    log_directory.mkdir(parents=True, exist_ok=True)

    log_file = log_directory / "engine_dj_auto_sync.log"

    logger = logging.getLogger("engine_dj_auto_sync")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # Reuse the logger only if it already targets the requested file.
    if len(logger.handlers) == 2:
        for handler in logger.handlers:
            if isinstance(handler, RotatingFileHandler):
                if Path(handler.baseFilename) == log_file:
                    return logger

    # Remove and close outdated handlers before reconfiguration.
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler() if sys.stderr is not None else logging.NullHandler()
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger
