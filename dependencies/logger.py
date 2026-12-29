# =====================================
# Logging configuration
# - setup_logging() sets up logging for the application.
# - Logs are saved in logs/PenaiMcp.log and also shown in the terminal (stderr).
# - We do not use stdout because MCP uses stdout for communication in stdio mode.
#   Printing anything extra to stdout can disturb MCP communication.
# =====================================

import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

LOG_DIR = PROJECT_ROOT / "logs"
LOG_FILE = LOG_DIR / "PenaiMcp.log"

_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)s] - %(message)s"


def setup_logging(level: str | int = logging.INFO) -> None:
    """Attach a file handler and a stderr handler to the root logger (safe to call more than once)."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    formatter = logging.Formatter(_FORMAT)

    if not any(isinstance(h, logging.FileHandler) for h in root_logger.handlers):
        file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    if not any(type(h) is logging.StreamHandler for h in root_logger.handlers):
        stderr_handler = logging.StreamHandler(sys.stderr)
        stderr_handler.setFormatter(formatter)
        root_logger.addHandler(stderr_handler)
