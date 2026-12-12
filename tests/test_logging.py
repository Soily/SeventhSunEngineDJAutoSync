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
