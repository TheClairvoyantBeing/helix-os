"""
KERNEL - Intelligent 5-Phase File Organization System

A comprehensive system for organizing files using:
  - Phase 1: Audit    - File scanning and duplicate detection (MD5)
  - Phase 2: Classify - Content extraction and AI categorization (Ollama)
  - Phase 3: Move     - Intelligent routing with SHA-256 verification
  - Phase 4: Index    - Full-text search (SQLite FTS5) + semantic search
  - Phase 5: Search   - Advanced querying with filters and REPL

Main Entry Point:
    python -m kernel.kernel run-all --root ~/Documents --output KERNEL/
    python -m kernel.kernel search "query" --limit 20
    python -m kernel.kernel audit --root ~/Downloads --workers 4

All components support structured JSON logging for monitoring and automation.
"""

__version__ = "2.0.0"
__author__ = "KERNEL Contributors"

from config import Config
from logger import get_logger, setup_global_logger

__all__ = [
    "Config",
    "get_logger",
    "setup_global_logger",
]
