import logging
from logging.handlers import RotatingFileHandler
from .app_paths import LOGS_FOLDER, MAIN_LOG_FILE

_is_logger_initialized = False


def get_logger():
    global _is_logger_initialized
    app_logger = logging.getLogger("drivesync")
    if not _is_logger_initialized:
        LOGS_FOLDER.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            MAIN_LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        app_logger.addHandler(file_handler)
        app_logger.setLevel(logging.INFO)
        _is_logger_initialized = True
    return app_logger