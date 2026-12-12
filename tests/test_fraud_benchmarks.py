import unittest

import numpy as np

from src.fraud_benchmarks import choose_threshold, chronological_masks, evaluate


class FraudBenchmarkTests(unittest.TestCase):
    def test_chronological_split_covers_rows_and_keeps_ties_together(self):
        offsets = np.array([4, 0, 5, 1, 2, 9, 5, 7, 8, 3])
        fit, validation, test = chronological_masks(offsets)
        np.testing.assert_array_equal(fit.astype(int) + validation + test, np.ones(len(offsets)))
        self.assertTrue(fit[offsets == 5].all())
        self.assertLess(offsets[fit].max(), offsets[validation].min())
        self.assertLess(offsets[validation].max(), offsets[test].min())

    def test_chronological_split_rejects_unsplittable_ties(self):
        with self.assertRaisesRegex(ValueError, "three disjoint"):
            chronological_masks(np.array([0, 1, 1, 1, 1, 1, 2]))

    def test_validation_threshold_and_alert_counts(self):
        labels = np.array([0, 1, 0, 1])
        scores = np.array([0.30, 0.45, 0.1, 0.87])
        threshold = choose_threshold(labels, scores)
        self.assertEqual(threshold, 0.45)
        result = evaluate(labels, scores, threshold)
        self.assertEqual(result["true_positive"], 2)
        self.assertEqual(result["false_positive"], 0)
        self.assertEqual(result["f1"], 1.0)
