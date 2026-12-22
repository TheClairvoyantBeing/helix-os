"""
utils.py
--------
Shared utilities for KERNEL: retry logic, validation, file operations, etc.

Usage:
    from utils import retry, human_size, validate_csv

    @retry(max_attempts=3, backoff=2)
    def my_api_call():
        ...
"""

import os
import sys
import time
import hashlib
import subprocess
from pathlib import Path
from typing import Callable, Any, TypeVar
from functools import wraps
from datetime import datetime

from logger import get_logger

log = get_logger(__name__)

T = TypeVar("T")


# ─── Retry decorator ──────────────────────────────────────────────────────────

def retry(
    max_attempts: int = 3,
    backoff: float = 1.0,
    jitter: bool = True,
    on_exception: Callable[[Exception], bool] = lambda e: True,
):
    """
    Decorator for automatic retry with exponential backoff.

    Args:
        max_attempts: Maximum number of attempts
        backoff: Backoff multiplier (1.0 = no backoff)
        jitter: Add random jitter to backoff (0-25%)
        on_exception: Predicate to decide if exception should trigger retry

    Example:
        @retry(max_attempts=3, backoff=2)
        def flaky_function():
            ...
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exc = e
                    if not on_exception(e) or attempt == max_attempts:
                        raise

                    wait_time = (backoff ** (attempt - 1))
                    if jitter:
                        import random
                        wait_time *= (1 + random.random() * 0.25)

                    log.warning(
                        f"Attempt {attempt}/{max_attempts} failed, retrying in {wait_time:.2f}s",
                        extra={"function": func.__name__, "error": str(e)}
                    )
                    time.sleep(wait_time)

            raise last_exc or Exception("All retries exhausted")

        return wrapper

    return decorator


# ─── File utilities ──────────────────────────────────────────────────────────

def human_size(n_bytes: int) -> str:
    """Convert bytes to human-readable string."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n_bytes < 1024:
            return f"{n_bytes:.1f} {unit}"
        n_bytes /= 1024
    return f"{n_bytes:.1f} PB"


def md5_file(path: Path, chunk: int = 65536) -> str:
    """Compute MD5 hash of a file."""
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except Exception as e:
        log.error(f"Cannot hash {path}: {e}")
        return "ERROR"


def sha256_file(path: Path, chunk: int = 65536) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except Exception as e:
        log.error(f"Cannot hash {path}: {e}")
        return "ERROR"


def safe_copy(src: Path, dst: Path, verify: bool = True) -> bool:
    """
    Safely copy file from src to dst with optional SHA256 verification.

    Args:
        src: Source file path
        dst: Destination file path
        verify: If True, compare SHA256 after copy

    Returns:
        True if successful, False otherwise
    """
    import shutil

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)

        # Check if destination exists
        if dst.exists():
            log.warning(f"Destination exists, will overwrite: {dst}")

        # Copy file
        shutil.copy2(src, dst)

        # Verify
        if verify:
            src_hash = sha256_file(src)
            dst_hash = sha256_file(dst)
            if src_hash != dst_hash:
                dst.unlink()
                raise ValueError(f"Hash mismatch after copy: {src_hash} != {dst_hash}")

        log.debug(f"Copied {src} -> {dst}")
        return True

    except Exception as e:
        log.error(f"Copy failed: {e}")
        return False


def open_file_explorer(path: Path) -> bool:
    """Open file/folder in system file explorer."""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore
            return True
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=True)
            return True
        else:
            subprocess.run(["xdg-open", str(path)], check=True)
            return True
    except Exception as e:
        log.error(f"Cannot open explorer: {e}")
        return False


# ─── Validation utilities ────────────────────────────────────────────────────

def validate_csv_columns(path: Path, required_columns: list[str]) -> bool:
    """Check if CSV has all required columns."""
    import csv

    try:
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                log.error(f"CSV has no headers: {path}")
                return False

            missing = set(required_columns) - set(reader.fieldnames or [])
            if missing:
                log.error(f"CSV missing columns {missing}: {path}")
                return False
            return True

    except Exception as e:
        log.error(f"Cannot validate CSV: {e}")
        return False


def read_csv_dict(path: Path) -> list[dict]:
    """Read CSV and return list of dicts with error handling."""
    import csv

    try:
        with open(path, "r", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception as e:
        log.error(f"Cannot read CSV {path}: {e}")
        return []


# ─── DateTime utilities ───────────────────────────────────────────────────────

def fmt_timestamp(ts: float) -> str:
    """Format unix timestamp to ISO-like string."""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def fmt_timestamp_compact() -> str:
    """Return current timestamp as compact string (YYYYMMDD_HHMMSS)."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


# ─── String utilities ────────────────────────────────────────────────────────

def truncate(text: str, max_len: int = 100, suffix: str = "...") -> str:
    """Truncate string to max length."""
    if len(text) <= max_len:
        return text
    return text[: max_len - len(suffix)] + suffix


def safe_path_char(name: str) -> str:
    """Replace unsafe filename characters with underscores."""
    unsafe = '<>:"|?*\\'
    for char in unsafe:
        name = name.replace(char, "_")
    return name


# ─── JSON utilities ──────────────────────────────────────────────────────────

def read_json(path: Path, default: Any = None) -> Any:
    """Read JSON file with error handling."""
    import json

    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:
        log.error(f"Cannot read JSON {path}: {e}")
        return default


def write_json(path: Path, data: Any, pretty: bool = True) -> bool:
    """Write JSON file with error handling."""
    import json

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2 if pretty else None, default=str)
        return True
    except Exception as e:
        log.error(f"Cannot write JSON {path}: {e}")
        return False


# ─── Directory utilities ──────────────────────────────────────────────────────

def get_tree_size(path: Path) -> int:
    """Get total size of directory recursively."""
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                total += entry.stat().st_size
    except Exception as exc:
        log.debug("Failed to compute directory size for %s: %s", path, exc)
    return total


def count_files(path: Path, pattern: str = "*") -> int:
    """Count files matching pattern in directory."""
    try:
        return sum(1 for _ in path.rglob(pattern) if _.is_file())
    except Exception:
        return 0


if __name__ == "__main__":
    # Test utilities
    from logger import setup_global_logger

    setup_global_logger("DEBUG", "text")

    print(f"Human size: {human_size(1234567890)}")
    print(f"Timestamp: {fmt_timestamp(time.time())}")
    print(f"Compact: {fmt_timestamp_compact()}")
    print(f"Truncate: {truncate('This is a very long string', 20)}")
    print(f"Safe path: {safe_path_char('file<name>test.txt')}")
