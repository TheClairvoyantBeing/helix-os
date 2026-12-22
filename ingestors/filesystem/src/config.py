"""
config.py
---------
Centralized configuration management for KERNEL.
Load from environment variables or defaults.

Usage:
    from config import Config
    cfg = Config()
    print(cfg.OLLAMA_URL)
    print(cfg.get('OLLAMA_MODEL', 'qwen2.5:7b'))
"""

import logging
import os
import json
from typing import Any

log = logging.getLogger(__name__)


class Config:
    """Centralized config with env var support and sensible defaults."""

    # ─── Ollama / LLM settings ─────────────────────────────────────────────
    OLLAMA_URL = os.getenv("KERNEL_OLLAMA_URL", "http://localhost:11434/api/generate")
    OLLAMA_EMBED_URL = os.getenv("KERNEL_OLLAMA_EMBED_URL", "http://localhost:11434/api/embeddings")
    OLLAMA_MODEL = os.getenv("KERNEL_OLLAMA_MODEL", "qwen2.5:7b")
    OLLAMA_VISION_MODEL = os.getenv("KERNEL_OLLAMA_VISION", "moondream")
    OLLAMA_EMBED_MODEL = os.getenv("KERNEL_OLLAMA_EMBED", "nomic-embed-text")
    OLLAMA_TIMEOUT = int(os.getenv("KERNEL_OLLAMA_TIMEOUT", "120"))

    # ─── File processing settings ──────────────────────────────────────────
    TEXT_PREVIEW_CHARS = int(os.getenv("KERNEL_TEXT_PREVIEW", "2000"))
    MAX_SUMMARY_LENGTH = int(os.getenv("KERNEL_MAX_SUMMARY", "150"))
    VIDEO_FRAME_SAMPLES = int(os.getenv("KERNEL_VIDEO_FRAMES", "3"))
    AUDIO_SAMPLE_RATE = int(os.getenv("KERNEL_AUDIO_SAMPLE_RATE", "16000"))

    # ─── Parallel processing ──────────────────────────────────────────────
    MAX_WORKERS = int(os.getenv("KERNEL_MAX_WORKERS", "4"))
    BATCH_SIZE = int(os.getenv("KERNEL_BATCH_SIZE", "64"))

    # ─── Output and caching ────────────────────────────────────────────────
    CACHE_FILE = os.getenv("KERNEL_CACHE_FILE", "llm_cache_v2.json")
    CHROMA_DIR = os.getenv("KERNEL_CHROMA_DIR", "kernel_chroma")
    DB_FILE = os.getenv("KERNEL_DB_FILE", "kernel.db")

    # ─── Filesystem settings ──────────────────────────────────────────────
    SKIP_DIRS = {
        ".git", ".svn", ".hg",
        "node_modules", "__pycache__", ".mypy_cache",
        ".tox", "venv", ".venv", "env", ".env",
        "$Recycle.Bin", "System Volume Information",
        "Windows", "Program Files", "Program Files (x86)",
        "AppData",
    }

    # ─── Search settings ──────────────────────────────────────────────────
    DEFAULT_SEARCH_LIMIT = int(os.getenv("KERNEL_SEARCH_LIMIT", "15"))
    FTS_MAX_RESULTS = int(os.getenv("KERNEL_FTS_MAX", "20"))

    # ─── Logging ──────────────────────────────────────────────────────────
    LOG_LEVEL = os.getenv("KERNEL_LOG_LEVEL", "INFO")
    LOG_FORMAT = os.getenv("KERNEL_LOG_FORMAT", "json")  # "json" or "text"
    LOG_FILE = os.getenv("KERNEL_LOG_FILE", "kernel.log")

    # ─── Feature flags ────────────────────────────────────────────────────
    ENABLE_SEMANTIC_SEARCH = os.getenv("KERNEL_ENABLE_SEMANTIC", "true").lower() == "true"
    ENABLE_MULTIMODAL = os.getenv("KERNEL_ENABLE_MULTIMODAL", "true").lower() == "true"
    DRY_RUN_DEFAULT = os.getenv("KERNEL_DRY_RUN", "true").lower() == "true"

    @classmethod
    def get(cls, key: str, default: Any = None) -> Any:
        """Safely get a config value with fallback to default."""
        return getattr(cls, key, default)

    @classmethod
    def validate_ollama(cls) -> bool:
        """Check if Ollama is reachable."""
        import requests
        try:
            resp = requests.get(f"{cls.OLLAMA_URL.replace('/api/generate', '/api/tags')}", timeout=5)
            return resp.status_code == 200
        except Exception:
            return False

    @classmethod
    def validate_models(cls) -> list[str]:
        """Check which required models are available in Ollama."""
        import requests
        missing = []
        try:
            resp = requests.get(f"{cls.OLLAMA_URL.replace('/api/generate', '/api/tags')}", timeout=5)
            if resp.status_code == 200:
                available = [m["name"] for m in resp.json().get("models", [])]
                for model in [cls.OLLAMA_MODEL, cls.OLLAMA_VISION_MODEL, cls.OLLAMA_EMBED_MODEL]:
                    if not any(model in m for m in available):
                        missing.append(model)
        except Exception as exc:
            log.warning("Failed to query Ollama models for validation: %s", exc)
        return missing

    @classmethod
    def to_dict(cls) -> dict:
        """Export all config as dictionary (safe, no secrets)."""
        return {
            k: getattr(cls, k)
            for k in dir(cls)
            if not k.startswith("_") and k.isupper() and not callable(getattr(cls, k))
        }


if __name__ == "__main__":
    import json
    print(json.dumps(Config.to_dict(), indent=2, default=str))
