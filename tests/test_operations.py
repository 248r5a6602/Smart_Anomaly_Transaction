import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier

from src.operations import ReviewConflict, ReviewJournal


class ReviewJournalTests(unittest.TestCase):
    def test_restart_preserves_decisions_and_separates_cases(self):
        with TemporaryDirectory() as directory:
            journal = ReviewJournal(directory)
            first = journal.record("case-a", 0, "investigating", "Check source records")
            second = journal.record("case-a", 1, "closed", "Review completed")
            other = journal.record("case-b", 0, "investigating", "")
            reopened = ReviewJournal(directory)
            self.assertEqual(reopened.history("case-a"), [first, second])
            self.assertEqual(reopened.latest(), {"case-a": second, "case-b": other})
            self.assertEqual(reopened.history("unknown"), [])

    def test_simultaneous_updates_preserve_one_accepted_decision(self):
        with TemporaryDirectory() as directory:
            journal = ReviewJournal(directory)
            ready = Barrier(2)

            def save(note):
                ready.wait(timeout=5)
                try:
                    return journal.record("case-a", 0, "investigating", note)
                except ReviewConflict:
                    return None

            with ThreadPoolExecutor(max_workers=2) as workers:
                accepted = [result for result in workers.map(save, ["First", "Second"]) if result is not None]
            self.assertEqual(len(accepted), 1)
            self.assertEqual(journal.history("case-a"), accepted)
