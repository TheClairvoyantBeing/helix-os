#!/usr/bin/env python3
"""
Unit Tests for Obsidian Vault Integrity & Backup Engine
"""

import unittest
import json
import tempfile
import shutil
import zipfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from backup_vault import VaultValidator, IGNORED_PATTERNS


class TestObsidianVaultIntegrity(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.vault_path = Path(self.test_dir)
        self.validator = VaultValidator(self.test_dir)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_valid_canvas_structure(self):
        canvas_data = {
            "nodes": [
                {"id": "node-1", "type": "text", "text": "Goal A", "x": 0, "y": 0, "width": 100, "height": 50},
                {"id": "node-2", "type": "text", "text": "Goal B", "x": 200, "y": 0, "width": 100, "height": 50}
            ],
            "edges": [
                {"id": "edge-1", "fromNode": "node-1", "toNode": "node-2"}
            ]
        }
        canvas_file = self.vault_path / "valid.canvas"
        with open(canvas_file, "w", encoding="utf-8") as f:
            json.dump(canvas_data, f)

        valid, errors, stats = self.validator.validate_canvas_file(canvas_file)
        self.assertTrue(valid)
        self.assertEqual(len(errors), 0)
        self.assertEqual(stats["nodes"], 2)
        self.assertEqual(stats["edges"], 1)

    def test_dangling_edge_detection(self):
        canvas_data = {
            "nodes": [
                {"id": "node-1", "type": "text", "text": "Goal A", "x": 0, "y": 0, "width": 100, "height": 50}
            ],
            "edges": [
                {"id": "edge-broken", "fromNode": "node-1", "toNode": "node-999"}
            ]
        }
        canvas_file = self.vault_path / "broken.canvas"
        with open(canvas_file, "w", encoding="utf-8") as f:
            json.dump(canvas_data, f)

        valid, errors, stats = self.validator.validate_canvas_file(canvas_file)
        self.assertFalse(valid)
        self.assertTrue(any("unknown toNode" in e for e in errors))

    def test_duplicate_node_ids(self):
        canvas_data = {
            "nodes": [
                {"id": "node-dup", "type": "text", "text": "1", "x": 0, "y": 0, "width": 50, "height": 50},
                {"id": "node-dup", "type": "text", "text": "2", "x": 10, "y": 10, "width": 50, "height": 50}
            ],
            "edges": []
        }
        canvas_file = self.vault_path / "dup.canvas"
        with open(canvas_file, "w", encoding="utf-8") as f:
            json.dump(canvas_data, f)

        valid, errors, stats = self.validator.validate_canvas_file(canvas_file)
        self.assertFalse(valid)
        self.assertTrue(any("Duplicate node id" in e for e in errors))

    def test_markdown_wikilink_extraction(self):
        md_file = self.vault_path / "notes.md"
        with open(md_file, "w", encoding="utf-8") as f:
            f.write("# Daily Note\nSee also [[Machine Learning|ML]] and [[Goals#Q3]].\nDone.")

        valid, errors, links = self.validator.validate_markdown_file(md_file)
        self.assertTrue(valid)
        self.assertIn("Machine Learning", links)
        self.assertIn("Goals", links)

    def test_manifest_and_backup_archive(self):
        # Create a sample markdown file
        doc = self.vault_path / "sample.md"
        doc.write_text("Hello Vault", encoding="utf-8")

        manifest = self.validator.generate_manifest()
        self.assertIn("sample.md", manifest)
        self.assertEqual(len(manifest["sample.md"]), 64)

        # Create zip backup
        backup_zip = self.vault_path / "backups" / "vault_backup.zip"
        zip_path = self.validator.create_backup_archive(str(backup_zip))
        self.assertTrue(Path(zip_path).exists())

        with zipfile.ZipFile(zip_path, "r") as zf:
            namelist = zf.namelist()
            self.assertIn("sample.md", namelist)
            # Ignored paths like backups/ should not be included
            self.assertFalse(any("backups" in n for n in namelist))

    def test_production_vault_files(self):
        # Validate actual repo root files
        repo_root = Path(__file__).parent.parent
        repo_validator = VaultValidator(str(repo_root))
        results = repo_validator.run_full_validation()
        self.assertTrue(results["valid"], f"Production vault failed validation: {results['errors']}")
        self.assertGreaterEqual(results["total_nodes"], 6)
        self.assertGreaterEqual(results["total_edges"], 4)


if __name__ == "__main__":
    unittest.main()
