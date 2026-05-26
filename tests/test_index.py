"""
test_index.py - Tests for KERNEL Phase 4: File Indexer

Tests SQLite FTS5 indexing, CSV ingestion, and search functionality.
"""

import pytest
import sqlite3
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from file_index import open_db, ingest_csv, fts_search, get_meta, save_meta


@pytest.fixture
def test_db():
    """Create a temporary test database."""
    with TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = open_db(db_path)
        yield conn, db_path
        conn.close()


@pytest.fixture
def sample_csv(tmp_path):
    """Create a sample classified CSV file."""
    csv_file = tmp_path / "classified.csv"
    
    rows = [
        {
            "path": "/files/document1.pdf",
            "filename": "document1.pdf",
            "extension": ".pdf",
            "category": "Document",
            "subcategory": "Academic",
            "size_bytes": "1024000",
            "size_human": "1.0 MB",
            "created": "2025-01-15 10:00:00",
            "modified": "2025-01-15 10:00:00",
            "md5_hash": "abc123",
            "is_duplicate": "NO",
            "duplicate_of": "",
            "tags": "paper, research, machine learning",
            "summary": "A comprehensive study on neural networks and deep learning",
            "classifier": "ollama-qwen",
            "intelligence_level": "high",
        },
        {
            "path": "/files/code.py",
            "filename": "model.py",
            "extension": ".py",
            "category": "Code",
            "subcategory": "Python",
            "size_bytes": "5000",
            "size_human": "5.0 KB",
            "created": "2025-01-10 14:30:00",
            "modified": "2025-01-10 14:30:00",
            "md5_hash": "def456",
            "is_duplicate": "NO",
            "duplicate_of": "",
            "tags": "pytorch, training, model",
            "summary": "PyTorch model implementation for image classification",
            "classifier": "ollama-qwen",
            "intelligence_level": "high",
        },
        {
            "path": "/files/data.csv",
            "filename": "dataset.csv",
            "extension": ".csv",
            "category": "Data",
            "subcategory": "Raw",
            "size_bytes": "2000000",
            "size_human": "2.0 MB",
            "created": "2025-01-01 09:00:00",
            "modified": "2025-01-01 09:00:00",
            "md5_hash": "ghi789",
            "is_duplicate": "NO",
            "duplicate_of": "",
            "tags": "dataset, training, features",
            "summary": "Training dataset with 10000 samples",
            "classifier": "ollama-qwen",
            "intelligence_level": "medium",
        },
    ]
    
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    
    return csv_file


class TestDatabaseSetup:
    """Test database initialization and schema."""

    def test_open_db_creates_schema(self, test_db):
        """Opening DB should create schema and tables."""
        conn, _ = test_db
        
        # Check files table exists
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='files'"
        )
        assert cursor.fetchone() is not None
        
        # Check FTS5 table exists
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='files_fts'"
        )
        assert cursor.fetchone() is not None


class TestIngestion:
    """Test CSV ingestion."""

    def test_ingest_csv(self, test_db, sample_csv):
        """Should ingest CSV correctly."""
        conn, _ = test_db
        
        count = ingest_csv(conn, sample_csv)
        
        assert count == 3
        
        # Verify data in database
        rows = conn.execute("SELECT COUNT(*) as cnt FROM files").fetchone()
        assert rows["cnt"] == 3

    def test_ingest_csv_idempotent(self, test_db, sample_csv):
        """Re-ingesting should be safe (idempotent)."""
        conn, _ = test_db
        
        ingest_csv(conn, sample_csv)
        ingest_csv(conn, sample_csv)  # Ingest again
        
        rows = conn.execute("SELECT COUNT(*) as cnt FROM files").fetchone()
        assert rows["cnt"] == 3  # Should still be 3, not 6

    def test_ingest_csv_empty(self, test_db, tmp_path):
        """Empty CSV should be handled."""
        conn, _ = test_db
        
        empty_csv = tmp_path / "empty.csv"
        with open(empty_csv, "w", newline="", encoding="utf-8") as f:
            f.write("path,filename\n")  # Just header
        
        count = ingest_csv(conn, empty_csv)
        assert count == 0


class TestFTSSearch:
    """Test full-text search functionality."""

    def test_fts_search_basic(self, test_db, sample_csv):
        """Basic FTS search should work."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        hits = fts_search(conn, "neural networks")
        
        assert len(hits) > 0
        assert any(h["filename"] == "document1.pdf" for h in hits)

    def test_fts_search_empty_query(self, test_db, sample_csv):
        """Empty query should return no results."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        hits = fts_search(conn, "")
        assert hits == []

    def test_fts_search_with_category_filter(self, test_db, sample_csv):
        """Should filter by category."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        hits = fts_search(conn, "model", category="Code")
        
        assert len(hits) > 0
        assert all(h["category"] == "Code" for h in hits)

    def test_fts_search_no_results(self, test_db, sample_csv):
        """Query with no results should return empty list."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        hits = fts_search(conn, "nonexistentquery123")
        assert hits == []

    def test_fts_search_limit(self, test_db, sample_csv):
        """Should respect limit parameter."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        hits = fts_search(conn, "model dataset paper", limit=1)
        assert len(hits) <= 1


class TestMetadata:
    """Test metadata storage and retrieval."""

    def test_save_and_get_meta(self, test_db):
        """Should save and retrieve metadata."""
        conn, _ = test_db
        
        save_meta(conn, "test_key", "test_value")
        value = get_meta(conn, "test_key")
        
        assert value == "test_value"

    def test_get_missing_meta(self, test_db):
        """Getting missing key should return None."""
        conn, _ = test_db
        
        value = get_meta(conn, "nonexistent_key")
        assert value is None

    def test_update_meta(self, test_db):
        """Updating metadata should work."""
        conn, _ = test_db
        
        save_meta(conn, "key", "value1")
        save_meta(conn, "key", "value2")
        
        value = get_meta(conn, "key")
        assert value == "value2"


class TestIndexStats:
    """Test index statistics."""

    def test_file_count(self, test_db, sample_csv):
        """Should count files correctly."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        row = conn.execute("SELECT COUNT(*) as cnt FROM files").fetchone()
        assert row["cnt"] == 3

    def test_category_stats(self, test_db, sample_csv):
        """Should track categories."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        rows = conn.execute(
            "SELECT category FROM files GROUP BY category"
        ).fetchall()
        
        categories = [r["category"] for r in rows]
        assert "Document" in categories
        assert "Code" in categories
        assert "Data" in categories

    def test_duplicate_tracking(self, test_db, sample_csv):
        """Should track duplicates."""
        conn, _ = test_db
        ingest_csv(conn, sample_csv)
        
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM files WHERE is_duplicate = 'DUPLICATE'"
        ).fetchone()
        
        assert row["cnt"] == 0  # Sample has no duplicates


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
