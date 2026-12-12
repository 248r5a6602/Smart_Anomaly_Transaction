import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.operations import ReviewJournal
from tools.review_store import snapshot


class RecoveryTests(unittest.TestCase):
    def test_saved_snapshot_restores_the_review_history_at_backup_time(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            current = ReviewJournal(root / "live")
            decision = current.record("sample", 0, "investigating", "Check the invoice.")
            saved = root / "backup" / "review.sqlite3"
            snapshot(current.path, saved)
            current.record("sample", 1, "closed", "Finished")
            with self.assertRaises(FileExistsError):
                snapshot(current.path, saved)
            restored = root / "restored"
            snapshot(saved, restored / "reviews.sqlite3")
            self.assertEqual(ReviewJournal(restored).history("sample"), [decision])
            self.assertEqual(len(current.history("sample")), 2)
