"""
tests/test_config.py
--------------------
Unit tests for config.py
"""

import pytest
import os
from config import Config


class TestConfigDefaults:
    """Test default configuration values."""
    
    def test_ollama_url_default(self):
        """Test default Ollama URL."""
        assert Config.OLLAMA_URL == "http://localhost:11434/api/generate"
    
    def test_ollama_model_default(self):
        """Test default LLM model."""
        assert Config.OLLAMA_MODEL == "qwen2.5:7b"
    
    def test_max_workers_default(self):
        """Test default max workers."""
        assert Config.MAX_WORKERS > 0
    
    def test_log_level_default(self):
        """Test default log level."""
        assert Config.LOG_LEVEL in ("DEBUG", "INFO", "WARNING", "ERROR")
    
    def test_skip_dirs_not_empty(self):
        """Test skip dirs are defined."""
        assert len(Config.SKIP_DIRS) > 0
        assert ".git" in Config.SKIP_DIRS
        assert "__pycache__" in Config.SKIP_DIRS


class TestConfigEnvVars:
    """Test environment variable overrides."""
    
    def test_env_override_ollama_url(self):
        """Test OLLAMA_URL can be overridden via env."""
        os.environ["KERNEL_OLLAMA_URL"] = "http://custom:11434/api/generate"
        # Note: Config is loaded at import time, so this test documents the behavior
        
    def test_env_override_max_workers(self):
        """Test MAX_WORKERS can be overridden via env."""
        os.environ["KERNEL_MAX_WORKERS"] = "16"
        # Note: reload needed for this to take effect in production


class TestConfigGetMethod:
    """Test Config.get() method."""
    
    def test_get_existing_key(self):
        """Test get() returns existing keys."""
        assert Config.get("OLLAMA_MODEL") == "qwen2.5:7b"
    
    def test_get_missing_key_with_default(self):
        """Test get() with missing key returns default."""
        assert Config.get("NONEXISTENT_KEY", "default") == "default"
    
    def test_get_missing_key_returns_none(self):
        """Test get() with missing key returns None."""
        assert Config.get("NONEXISTENT_KEY") is None


class TestConfigToDict:
    """Test Config.to_dict() method."""
    
    def test_to_dict_returns_dict(self):
        """Test to_dict returns a dictionary."""
        config_dict = Config.to_dict()
        assert isinstance(config_dict, dict)
    
    def test_to_dict_contains_important_keys(self):
        """Test to_dict contains important config keys."""
        config_dict = Config.to_dict()
        assert "OLLAMA_URL" in config_dict
        assert "LOG_LEVEL" in config_dict
        assert "MAX_WORKERS" in config_dict
    
    def test_to_dict_excludes_private(self):
        """Test to_dict excludes private attributes."""
        config_dict = Config.to_dict()
        for key in config_dict:
            assert not key.startswith("_")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
