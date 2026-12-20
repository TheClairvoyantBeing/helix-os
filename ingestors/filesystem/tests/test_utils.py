"""
tests/test_utils.py
-------------------
Unit tests for utils.py
"""

import pytest
import time
from pathlib import Path
from utils import (
    human_size, md5_file, sha256_file, retry, truncate, safe_path_char,
    fmt_timestamp_compact, count_files
)


class TestHumanSize:
    """Test human_size function."""
    
    def test_bytes(self):
        """Test bytes formatting."""
        assert human_size(512) == "512.0 B"
    
    def test_kilobytes(self):
        """Test kilobytes formatting."""
        assert human_size(1024) == "1.0 KB"
    
    def test_megabytes(self):
        """Test megabytes formatting."""
        assert human_size(1024 ** 2) == "1.0 MB"
    
    def test_gigabytes(self):
        """Test gigabytes formatting."""
        assert human_size(1024 ** 3) == "1.0 GB"
    
    def test_zero_bytes(self):
        """Test zero bytes."""
        assert human_size(0) == "0.0 B"


class TestTruncate:
    """Test truncate function."""
    
    def test_short_string(self):
        """Test truncate doesn't modify short strings."""
        text = "short"
        assert truncate(text, 100) == "short"
    
    def test_long_string(self):
        """Test truncate handles long strings."""
        text = "a" * 100
        result = truncate(text, 10, suffix="...")
        assert len(result) == 10
        assert result.endswith("...")
    
    def test_custom_suffix(self):
        """Test truncate with custom suffix."""
        text = "abcdefghij"
        result = truncate(text, 5, suffix=">>")
        assert result.endswith(">>")


class TestSafePathChar:
    """Test safe_path_char function."""
    
    def test_unsafe_characters_replaced(self):
        """Test unsafe characters are replaced."""
        unsafe = "file<name>test.txt"
        result = safe_path_char(unsafe)
        assert "<" not in result
        assert ">" not in result
        assert "_" in result
    
    def test_safe_characters_preserved(self):
        """Test safe characters are preserved."""
        safe = "file_name-123.txt"
        result = safe_path_char(safe)
        assert result == safe


class TestFmtTimestampCompact:
    """Test fmt_timestamp_compact function."""
    
    def test_format_matches_pattern(self):
        """Test compact timestamp matches expected pattern."""
        ts = fmt_timestamp_compact()
        assert len(ts) == 15  # YYYYMMDD_HHMMSS
        assert ts[8] == "_"


class TestRetryDecorator:
    """Test @retry decorator."""
    
    def test_retry_success_first_attempt(self):
        """Test retry succeeds on first attempt."""
        call_count = 0
        
        @retry(max_attempts=3)
        def succeeds_first():
            nonlocal call_count
            call_count += 1
            return "success"
        
        result = succeeds_first()
        assert result == "success"
        assert call_count == 1
    
    def test_retry_succeeds_after_failures(self):
        """Test retry eventually succeeds."""
        call_count = 0
        
        @retry(max_attempts=3, backoff=0.01)
        def fails_twice_then_succeeds():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("temp error")
            return "success"
        
        result = fails_twice_then_succeeds()
        assert result == "success"
        assert call_count == 3
    
    def test_retry_exhausts_attempts(self):
        """Test retry raises after all attempts exhausted."""
        @retry(max_attempts=2, backoff=0.01)
        def always_fails():
            raise ValueError("always fails")
        
        with pytest.raises(ValueError):
            always_fails()


class TestCountFiles:
    """Test count_files function."""
    
    def test_count_files_in_temp_dir(self, tmp_path):
        """Test count_files counts files correctly."""
        # Create test files
        (tmp_path / "file1.txt").touch()
        (tmp_path / "file2.txt").touch()
        (tmp_path / "subdir").mkdir()
        (tmp_path / "subdir" / "file3.txt").touch()
        
        count = count_files(tmp_path, "*.txt")
        assert count == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
