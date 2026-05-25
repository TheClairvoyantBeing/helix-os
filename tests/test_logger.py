"""
tests/test_logger.py
--------------------
Unit tests for logger.py
"""

import pytest
import logging
from logger import get_logger, JSONFormatter, TextFormatter, setup_global_logger


class TestGetLogger:
    """Test get_logger function."""
    
    def test_get_logger_returns_logger(self):
        """Test get_logger returns a Logger instance."""
        log = get_logger("test")
        assert isinstance(log, logging.Logger)
        assert log.name == "test"
    
    def test_multiple_calls_same_logger(self):
        """Test multiple calls return same logger."""
        log1 = get_logger("test_logger")
        log2 = get_logger("test_logger")
        assert log1 is log2
    
    def test_logger_has_handlers(self):
        """Test logger has handlers configured."""
        log = get_logger("test_handler")
        assert len(log.handlers) > 0


class TestJSONFormatter:
    """Test JSONFormatter class."""
    
    def test_json_formatter_creates_json(self):
        """Test JSONFormatter outputs JSON."""
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Test message",
            args=(),
            exc_info=None
        )
        output = formatter.format(record)
        assert '"level": "INFO"' in output
        assert '"message": "Test message"' in output
    
    def test_json_formatter_includes_timestamp(self):
        """Test JSONFormatter includes timestamp."""
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Test",
            args=(),
            exc_info=None
        )
        output = formatter.format(record)
        assert '"timestamp":' in output


class TestTextFormatter:
    """Test TextFormatter class."""
    
    def test_text_formatter_creates_text(self):
        """Test TextFormatter outputs readable text."""
        formatter = TextFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Test message",
            args=(),
            exc_info=None
        )
        output = formatter.format(record)
        assert "INFO" in output
        assert "Test message" in output
        assert "test" in output


class TestSetupGlobalLogger:
    """Test setup_global_logger function."""
    
    def test_setup_changes_global_logger(self):
        """Test setup_global_logger configures root logger."""
        setup_global_logger(level="DEBUG", fmt="text")
        root = logging.getLogger()
        assert root.level == logging.DEBUG


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
