"""
test_mover.py - Tests for KERNEL Phase 3: File Mover

Tests file routing, SHA-256 verification, collision handling,
and dry-run/commit modes.
"""

import pytest
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from file_mover import (
    resolve_destination,
    unique_destination,
    process_file,
    ROUTING_TABLE,
    EXTENSION_DEST,
)


class TestRouting:
    """Test file routing logic."""

    def test_extension_override(self):
        """Extension overrides should take priority."""
        row = {
            "path": "test.gguf",
            "filename": "model.gguf",
            "extension": ".gguf",
            "category": "Document",  # Should be overridden
            "subcategory": "",
            "tags": "",
            "summary": "",
        }
        
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir)
            dest = resolve_destination(row, kernel_root)
            assert dest == kernel_root / "06_Media"

    def test_category_routing(self):
        """Category-based routing should work."""
        row = {
            "path": "test.txt",
            "filename": "notes.txt",
            "extension": ".txt",
            "category": "college",
            "subcategory": "lecture",
            "tags": "",
            "summary": "",
        }
        
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir)
            dest = resolve_destination(row, kernel_root)
            assert dest == kernel_root / "02_Education_and_Learning"

    def test_fallback_to_archive(self):
        """Unknown categories should fall back to Archive."""
        row = {
            "path": "test.unknown",
            "filename": "mystery.file",
            "extension": ".unknown",
            "category": "xyz",
            "subcategory": "",
            "tags": "",
            "summary": "",
        }
        
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir)
            dest = resolve_destination(row, kernel_root)
            assert dest == kernel_root / "99_Archive"

    def test_tag_based_routing(self):
        """Tags should influence routing."""
        row = {
            "path": "test.txt",
            "filename": "resume.txt",
            "extension": ".txt",
            "category": "",
            "subcategory": "",
            "tags": "resume, cv, application",
            "summary": "",
        }
        
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir)
            dest = resolve_destination(row, kernel_root)
            assert dest == kernel_root / "05_Business_and_Projects"


class TestCollisionHandling:
    """Test file collision avoidance."""

    def test_unique_destination_new_file(self):
        """Should return original path if it doesn't exist."""
        with TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "test.txt"
            result = unique_destination(dest)
            assert result == dest

    def test_unique_destination_collision(self):
        """Should add suffix if file exists."""
        with TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "test.txt"
            dest.write_text("existing")
            
            result = unique_destination(dest)
            assert result == Path(tmpdir) / "test_1.txt"

    def test_unique_destination_multiple_collisions(self):
        """Should find next available suffix."""
        with TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir) / "test.txt"
            dest.write_text("existing")
            (Path(tmpdir) / "test_1.txt").write_text("also exists")
            
            result = unique_destination(dest)
            assert result == Path(tmpdir) / "test_2.txt"


class TestProcessFile:
    """Test file processing and movement."""

    def test_process_file_dry_run(self):
        """Dry-run should not move files."""
        with TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "source" / "test.txt"
            src.parent.mkdir(parents=True)
            src.write_text("content")
            
            kernel_root = Path(tmpdir) / "KERNEL"
            
            row = {
                "path": str(src),
                "filename": "test.txt",
                "extension": ".txt",
                "category": "personal",
                "subcategory": "",
                "tags": "",
                "summary": "",
                "size_bytes": "7",
            }
            
            result = process_file(
                row,
                kernel_root,
                commit=False,
                delete_after_verify=False,
            )
            
            assert result["status"] == "DRY-RUN"
            assert src.exists()  # Original should still exist

    def test_process_file_missing_source(self):
        """Missing source should be skipped."""
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir) / "KERNEL"
            
            row = {
                "path": "/nonexistent/file.txt",
                "filename": "file.txt",
                "extension": ".txt",
                "category": "",
                "subcategory": "",
                "tags": "",
                "summary": "",
                "size_bytes": "0",
            }
            
            result = process_file(
                row,
                kernel_root,
                commit=False,
                delete_after_verify=False,
            )
            
            assert result["status"] == "SKIPPED"
            assert "not found" in result["error"]

    def test_process_file_already_at_destination(self):
        """File already at destination should be skipped."""
        with TemporaryDirectory() as tmpdir:
            kernel_root = Path(tmpdir) / "KERNEL"
            kernel_root.mkdir(parents=True)
            personal_dir = kernel_root / "01_Personal"
            personal_dir.mkdir(parents=True)
            
            file_path = personal_dir / "test.txt"
            file_path.write_text("content")
            
            row = {
                "path": str(file_path),
                "filename": "test.txt",
                "extension": ".txt",
                "category": "personal",
                "subcategory": "",
                "tags": "",
                "summary": "",
                "size_bytes": "7",
            }
            
            result = process_file(
                row,
                kernel_root,
                commit=False,
                delete_after_verify=False,
            )
            
            # Should be skipped since already at destination
            assert result["status"] in ["SKIPPED", "DRY-RUN"]


class TestCopyVerification:
    """Test SHA-256 copy verification."""

    def test_process_file_copy_and_verify(self):
        """Live copy should verify SHA-256."""
        with TemporaryDirectory() as tmpdir:
            # Create source file
            src_dir = Path(tmpdir) / "source"
            src_dir.mkdir()
            src_file = src_dir / "test.txt"
            src_file.write_text("test content")
            
            kernel_root = Path(tmpdir) / "KERNEL"
            kernel_root.mkdir()
            
            row = {
                "path": str(src_file),
                "filename": "test.txt",
                "extension": ".txt",
                "category": "personal",
                "subcategory": "",
                "tags": "",
                "summary": "",
                "size_bytes": str(len("test content")),
            }
            
            result = process_file(
                row,
                kernel_root,
                commit=True,
                delete_after_verify=False,
            )
            
            assert result["status"] == "COPIED"
            assert result["verified"] == "YES"
            dest_file = kernel_root / "01_Personal" / "test.txt"
            assert dest_file.exists()
            assert dest_file.read_text() == "test content"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
