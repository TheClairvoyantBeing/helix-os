"""
logger.py
---------
Structured logging setup for KERNEL.
Supports both JSON and text formats with optional file output.

Usage:
    from logger import get_logger
    log = get_logger(__name__)
    log.info("Processing file", extra={"file": "test.pdf"})
"""

import logging
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from config import Config


class JSONFormatter(logging.Formatter):
    """Format logs as JSON lines for easy parsing."""

    def format(self, record: logging.LogRecord) -> str:
        log_obj = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)
        # Add any extra fields
        if hasattr(record, "extra_fields"):
            log_obj.update(record.extra_fields)
        return json.dumps(log_obj)


class TextFormatter(logging.Formatter):
    """Format logs as readable text with colors (if terminal)."""

    LEVELS = {
        "DEBUG": "\033[36m",      # cyan
        "INFO": "\033[92m",       # green
        "WARNING": "\033[93m",    # yellow
        "ERROR": "\033[91m",      # red
        "CRITICAL": "\033[95m",   # magenta
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        use_color = sys.stdout.isatty() and sys.stderr != sys.stdout
        level = record.levelname
        color = self.LEVELS.get(level, "") if use_color else ""

        msg = record.getMessage()
        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)

        timestamp = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        return f"{color}[{timestamp}] {level:8}{self.RESET if use_color else ''} {record.name}: {msg}"


def get_logger(name: str, level: Optional[str] = None) -> logging.Logger:
    """
    Get a configured logger instance.

    Args:
        name: Logger name (typically __name__)
        level: Log level override (DEBUG, INFO, WARNING, ERROR, CRITICAL)

    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)

    # Only configure if not already configured (avoid duplicate handlers)
    if not logger.handlers:
        log_level = level or Config.LOG_LEVEL
        logger.setLevel(getattr(logging, log_level))

        # Stdout handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(getattr(logging, log_level))

        # Choose formatter based on config
        if Config.LOG_FORMAT == "json":
            console_handler.setFormatter(JSONFormatter())
        else:
            console_handler.setFormatter(TextFormatter())

        logger.addHandler(console_handler)

        # File handler (if configured)
        if Config.LOG_FILE:
            try:
                log_path = Path(Config.LOG_FILE)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                file_handler = logging.FileHandler(log_path, encoding="utf-8")
                file_handler.setLevel(getattr(logging, log_level))
                file_handler.setFormatter(JSONFormatter())  # Always JSON for files
                logger.addHandler(file_handler)
            except Exception as e:
                print(f"Warning: Could not setup file logging: {e}", file=sys.stderr)

        # Prevent propagation to root logger
        logger.propagate = False

    return logger


def setup_global_logger(level: str = Config.LOG_LEVEL, fmt: str = Config.LOG_FORMAT) -> None:
    """Configure the root logger globally."""
    Config.LOG_LEVEL = level
    Config.LOG_FORMAT = fmt

    root = logging.getLogger()
    root.setLevel(getattr(logging, level))

    # Remove existing handlers
    for handler in root.handlers[:]:
        root.removeHandler(handler)

    # Add console handler
    console = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        console.setFormatter(JSONFormatter())
    else:
        console.setFormatter(TextFormatter())
    root.addHandler(console)


if __name__ == "__main__":
    # Test both formats
    print("=== TEXT FORMAT ===")
    setup_global_logger(level="DEBUG", fmt="text")
    log = get_logger(__name__)
    log.debug("Debug message", extra={"field": "value"})
    log.info("Info message")
    log.warning("Warning message")
    log.error("Error message")

    print("\n=== JSON FORMAT ===")
    setup_global_logger(level="DEBUG", fmt="json")
    log = get_logger(__name__)
    log.debug("Debug message")
    log.info("Info message")
    log.warning("Warning message")
