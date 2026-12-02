"""Automated Integration Tests for SynapseOS Personal Brain."""
import unittest
import tempfile
import shutil
from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent.parent / "helix"
sys.path.insert(0, str(BASE_DIR))

from hygiene import file_mover
from activity import activity_stream

class TestSynapseOSIntegrations(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.source_dir = self.temp_dir / "source"
        self.dest_dir = self.temp_dir / "vault"
        self.source_dir.mkdir()
        self.dest_dir.mkdir()
        self._orig_hygiene_db = file_mover.DB_PATH
        self._orig_activity_db = activity_stream.DB_PATH
        file_mover.DB_PATH = self.temp_dir / "hygiene_journal.db"
        activity_stream.DB_PATH = self.temp_dir / "activity_stream.db"
        file_mover.init_journal()
        activity_stream.init_activity_db()

    def tearDown(self):
        file_mover.DB_PATH = self._orig_hygiene_db
        activity_stream.DB_PATH = self._orig_activity_db
        shutil.rmtree(self.temp_dir)

    def test_file_classification_and_undo(self):
        test_file = self.source_dir / "research_paper.pdf"
        test_file.write_text("Mock PDF content", encoding="utf-8")

        # Classify & Move
        res = file_mover.organize_file(test_file, self.dest_dir)
        self.assertIsNotNone(res)
        self.assertEqual(res["category"], "Documents")
        self.assertTrue(Path(res["dest_path"]).exists())
        self.assertFalse(test_file.exists())

        # Test Undo
        undo_ok = file_mover.undo_move(res["move_id"])
        self.assertTrue(undo_ok)
        self.assertTrue(test_file.exists())
        self.assertFalse(Path(res["dest_path"]).exists())

    def test_activity_logging(self):
        act = activity_stream.log_activity(
            source="browser",
            action="visit",
            title="Transformer Attention Paper",
            url="https://arxiv.org/abs/1706.03762"
        )
        self.assertIsNotNone(act["id"])
        timeline = activity_stream.query_timeline(limit=5)
        self.assertTrue(any(t["title"] == "Transformer Attention Paper" for t in timeline))

if __name__ == "__main__":
    unittest.main()
