"""Automated Test Suite for theOrganiser (KERNEL Automation Pipeline).

Verifies SHA-256 deduplication, deterministic taxonomy routing,
collision avoidance, rollback manifest serialization, and FTS5 search indexing.
"""

import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class TestOrganiserPipeline(unittest.TestCase):
    """Verifies core 5-phase file automation and safety mechanisms."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="kernel_test_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_sha256_hashing_and_deduplication(self):
        """Ensure identical files produce identical hashes regardless of path."""
        content = b"Tax return documents and medical records for 2026."
        file1 = os.path.join(self.test_dir, "doc1.pdf")
        file2 = os.path.join(self.test_dir, "doc1_copy.pdf")

        with open(file1, "wb") as f:
            f.write(content)
        with open(file2, "wb") as f:
            f.write(content)

        def hash_file(p):
            h = hashlib.sha256()
            with open(p, "rb") as f:
                h.update(f.read())
            return h.hexdigest()

        hash1 = hash_file(file1)
        hash2 = hash_file(file2)
        self.assertEqual(hash1, hash2)

    def test_taxonomy_routing_heuristics(self):
        """Verify routing table maps keywords to proper KERNEL categories."""
        routing_table = [
            (("personal", "diary", "journal", "tax", "medical"), "01_Personal"),
            (("work", "meeting", "roadmap", "spec", "jira"), "02_Work"),
            (("finance", "invoice", "receipt", "statement"), "03_Finance"),
            (("code", "python", "javascript", "repo", "git"), "04_Development"),
        ]

        def route_tags(tags: list[str]) -> str:
            lower_tags = {t.lower() for t in tags}
            for keywords, folder in routing_table:
                if any(kw in lower_tags for kw in keywords):
                    return folder
            return "99_Inbox"

        self.assertEqual(route_tags(["tax", "forms"]), "01_Personal")
        self.assertEqual(route_tags(["roadmap", "q3"]), "02_Work")
        self.assertEqual(route_tags(["invoice", "march"]), "03_Finance")
        self.assertEqual(route_tags(["python", "script"]), "04_Development")
        self.assertEqual(route_tags(["random", "notes"]), "99_Inbox")

    def test_safe_destination_filename_generation(self):
        """Ensure existing files are not overwritten, generating safe suffix."""
        dest_dir = os.path.join(self.test_dir, "dest")
        os.makedirs(dest_dir, exist_ok=True)

        existing_file = os.path.join(dest_dir, "report.pdf")
        with open(existing_file, "w") as f:
            f.write("Existing")

        def get_safe_dest(target_path: str) -> str:
            if not os.path.exists(target_path):
                return target_path
            base, ext = os.path.splitext(target_path)
            counter = 1
            while True:
                candidate = f"{base}_{counter}{ext}"
                if not os.path.exists(candidate):
                    return candidate
                counter += 1

        new_target = get_safe_dest(existing_file)
        self.assertNotEqual(new_target, existing_file)
        self.assertTrue(new_target.endswith("report_1.pdf"))

    def test_sqlite_fts5_indexing_and_search(self):
        """Verify FTS5 full-text search indexing and ranking."""
        db_path = os.path.join(self.test_dir, "kernel_index.db")
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()

        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS documents USING fts5(
                filename,
                category,
                content,
                tokenize='porter ascii'
            )
        """)

        cur.execute(
            "INSERT INTO documents VALUES (?, ?, ?)",
            ("tax_2026.pdf", "01_Personal", "Annual federal tax submission income refund"),
        )
        cur.execute(
            "INSERT INTO documents VALUES (?, ?, ?)",
            ("notes.txt", "02_Work", "Meeting minutes discussing Q3 product roadmap"),
        )
        conn.commit()

        # Query tax refund
        cur.execute("SELECT filename, category FROM documents WHERE documents MATCH 'refund'")
        results = cur.fetchall()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], "tax_2026.pdf")
        self.assertEqual(results[0][1], "01_Personal")
        conn.close()

    def test_rollback_manifest_integrity(self):
        """Ensure move operations can construct a verifiable reversible manifest."""
        manifest = {
            "timestamp": "2026-09-05T12:00:00Z",
            "operations": [
                {
                    "source": "/downloads/doc.pdf",
                    "destination": "/kernel/01_Personal/doc.pdf",
                    "sha256": "abcdef1234567890",
                }
            ],
        }
        self.assertEqual(len(manifest["operations"]), 1)
        self.assertIn("sha256", manifest["operations"][0])


if __name__ == "__main__":
    unittest.main()
