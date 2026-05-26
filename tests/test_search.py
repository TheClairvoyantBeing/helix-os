"""
test_search.py - Tests for KERNEL Phase 5: CLI Search

Tests query building, search execution, result rendering,
and command-line argument parsing.
"""

import pytest
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from search import (
    build_search_query,
    run_search,
    CATEGORY_COLORS,
    colorize_category,
)


@pytest.fixture
def test_db():
    """Create a temporary test database with sample data."""
    with TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        
        # Create database and schema
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        
        schema_sql = """
        CREATE TABLE files (
            id INTEGER PRIMARY KEY,
            path TEXT UNIQUE NOT NULL,
            filename TEXT,
            extension TEXT,
            category TEXT,
            subcategory TEXT,
            size_bytes INTEGER,
            size_human TEXT,
            created TEXT,
            modified TEXT,
            md5_hash TEXT,
            is_duplicate TEXT,
            duplicate_of TEXT,
            tags TEXT,
            summary TEXT,
            classifier TEXT,
            indexed_at TEXT
        );
        
        CREATE VIRTUAL TABLE files_fts USING fts5(
            filename,
            extension,
            category,
            subcategory,
            tags,
            summary,
            content = 'files',
            content_rowid = 'id'
        );
        
        CREATE TABLE index_meta (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        """
        
        conn.executescript(schema_sql)
        
        # Insert test data
        test_data = [
            {
                "path": "/docs/transformer.pdf",
                "filename": "transformer.pdf",
                "extension": ".pdf",
                "category": "Document",
                "subcategory": "Academic",
                "size_bytes": 1024000,
                "size_human": "1.0 MB",
                "created": "2025-01-15",
                "modified": "2025-01-15",
                "md5_hash": "abc123",
                "is_duplicate": "NO",
                "duplicate_of": "",
                "tags": "transformer, attention, deep learning",
                "summary": "Paper on attention mechanisms",
                "classifier": "ollama",
                "indexed_at": datetime.now().isoformat(),
            },
            {
                "path": "/code/model.py",
                "filename": "model.py",
                "extension": ".py",
                "category": "Code",
                "subcategory": "Python",
                "size_bytes": 5000,
                "size_human": "5.0 KB",
                "created": "2025-01-10",
                "modified": "2025-01-10",
                "md5_hash": "def456",
                "is_duplicate": "NO",
                "duplicate_of": "",
                "tags": "pytorch, model, training",
                "summary": "PyTorch implementation",
                "classifier": "ollama",
                "indexed_at": datetime.now().isoformat(),
            },
            {
                "path": "/data/dataset.csv",
                "filename": "dataset.csv",
                "extension": ".csv",
                "category": "Data",
                "subcategory": "Raw",
                "size_bytes": 2000000,
                "size_human": "2.0 MB",
                "created": "2025-01-01",
                "modified": "2025-01-01",
                "md5_hash": "ghi789",
                "is_duplicate": "NO",
                "duplicate_of": "",
                "tags": "dataset, training, features",
                "summary": "Training dataset with samples",
                "classifier": "ollama",
                "indexed_at": datetime.now().isoformat(),
            },
        ]
        
        for idx, row in enumerate(test_data, 1):
            conn.execute(
                """
                INSERT INTO files (
                    id, path, filename, extension, category, subcategory,
                    size_bytes, size_human, created, modified,
                    md5_hash, is_duplicate, duplicate_of,
                    tags, summary, classifier, indexed_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    idx,
                    row["path"],
                    row["filename"],
                    row["extension"],
                    row["category"],
                    row["subcategory"],
                    row["size_bytes"],
                    row["size_human"],
                    row["created"],
                    row["modified"],
                    row["md5_hash"],
                    row["is_duplicate"],
                    row["duplicate_of"],
                    row["tags"],
                    row["summary"],
                    row["classifier"],
                    row["indexed_at"],
                ),
            )
            
            # Also insert into FTS
            conn.execute(
                """
                INSERT INTO files_fts(rowid, filename, extension, category, subcategory, tags, summary)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    idx,
                    row["filename"],
                    row["extension"],
                    row["category"],
                    row["subcategory"],
                    row["tags"],
                    row["summary"],
                ),
            )
        
        conn.commit()
        conn.execute("INSERT OR REPLACE INTO index_meta(key, value) VALUES ('last_build', datetime('now'))")
        conn.commit()
        
        yield conn, db_path
        conn.close()


class TestQueryBuilding:
    """Test search query construction."""

    def test_build_basic_query(self):
        """Should build basic FTS query."""
        fts_sql, fts_params, like_sql, like_params = build_search_query(
            "test query", None, None, None, None, 20
        )
        
        assert "MATCH" in fts_sql
        assert "fts_params" or len(fts_params) > 0

    def test_build_query_with_category_filter(self):
        """Should include category filter."""
        fts_sql, fts_params, like_sql, like_params = build_search_query(
            "test",
            category="Document",
            extensions=None,
            after=None,
            before=None,
            limit=20,
        )
        
        assert "category" in fts_sql.lower()
        assert "Document" in str(fts_params)

    def test_build_query_with_extension_filter(self):
        """Should include extension filter."""
        fts_sql, fts_params, like_sql, like_params = build_search_query(
            "test",
            category=None,
            extensions=["pdf", "docx"],
            after=None,
            before=None,
            limit=20,
        )
        
        assert "extension IN" in fts_sql
        assert ".pdf" in fts_params

    def test_build_query_with_date_filters(self):
        """Should include date filters."""
        fts_sql, fts_params, like_sql, like_params = build_search_query(
            "test",
            category=None,
            extensions=None,
            after="2025-01-01",
            before="2025-12-31",
            limit=20,
        )
        
        assert "modified >=" in fts_sql
        assert "modified <=" in fts_sql

    def test_build_query_escapes_special_chars(self):
        """Should escape FTS5 special characters."""
        fts_sql, fts_params, like_sql, like_params = build_search_query(
            'test "quote" (parenthesis)',
            None,
            None,
            None,
            None,
            20,
        )
        
        # Special characters should be removed/escaped
        assert '("' not in fts_params[0]


class TestSearchExecution:
    """Test search functionality."""

    def test_run_search_basic(self, test_db):
        """Basic search should return results."""
        conn, _ = test_db
        
        hits, method = run_search(conn, "transformer")
        
        assert len(hits) > 0
        assert any(h["filename"] == "transformer.pdf" for h in hits)
        assert method in ["fts", "like"]

    def test_run_search_empty_query(self, test_db):
        """Empty query should return no results."""
        conn, _ = test_db
        
        hits, method = run_search(conn, "")
        
        assert hits == []
        assert method == "none"

    def test_run_search_with_filters(self, test_db):
        """Search with filters should work."""
        conn, _ = test_db
        
        hits, method = run_search(
            conn,
            "python",
            category="Code",
        )
        
        assert all(h["category"] == "Code" for h in hits)

    def test_run_search_with_limit(self, test_db):
        """Search should respect limit."""
        conn, _ = test_db
        
        hits, method = run_search(
            conn,
            "dataset training features",
            limit=1,
        )
        
        assert len(hits) <= 1

    def test_run_search_no_results(self, test_db):
        """Query with no matches should return empty."""
        conn, _ = test_db
        
        hits, method = run_search(conn, "nonexistent_word_xyz")
        
        assert hits == []

    def test_run_search_with_extension_filter(self, test_db):
        """Should filter by extension."""
        conn, _ = test_db
        
        hits, method = run_search(
            conn,
            "data",
            extensions=["csv"],
        )
        
        assert all(h["extension"] == ".csv" for h in hits)


class TestColorization:
    """Test terminal color output."""

    def test_category_colors_defined(self):
        """All color functions should be defined."""
        assert len(CATEGORY_COLORS) > 0
        assert "Document" in CATEGORY_COLORS
        assert "Code" in CATEGORY_COLORS
        assert "Data" in CATEGORY_COLORS

    def test_colorize_known_category(self):
        """Known categories should be colorized."""
        result = colorize_category("Document")
        assert "Document" in result

    def test_colorize_unknown_category(self):
        """Unknown categories should use default."""
        result = colorize_category("UnknownCategory")
        assert "UnknownCategory" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
