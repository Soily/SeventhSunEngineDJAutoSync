from engine_dj_auto_sync.core.logging_setup import setup_logging


def test_logging_creates_file(tmp_path):
    logger = setup_logging(tmp_path)

    try:
        logger.info("Logging functionality test")

        log_file = tmp_path / "engine_dj_auto_sync.log"

        assert log_file.exists()
        assert "Logging functionality test" in log_file.read_text(
            encoding="utf-8"
        )
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_logging_directory_change(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"

    logger = setup_logging(first)

    try:
        logger.info("First directory message")

        logger = setup_logging(second)
        logger.info("Second directory message")

        first_log = (
            first / "engine_dj_auto_sync.log"
        ).read_text(encoding="utf-8")

        second_log = (
            second / "engine_dj_auto_sync.log"
        ).read_text(encoding="utf-8")

        assert "First directory message" in first_log
        assert "Second directory message" not in first_log
        assert "Second directory message" in second_log

    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_logging_repeated_initialization(tmp_path):
    logger = setup_logging(tmp_path)

    try:
        setup_logging(tmp_path)
        setup_logging(tmp_path)

        logger.info("Single log message")

        log_file = tmp_path / "engine_dj_auto_sync.log"
        content = log_file.read_text(encoding="utf-8")

        assert len(logger.handlers) == 2
        assert content.count("Single log message") == 1

    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)
