import unittest

import numpy as np
import pandas as pd

from src.anomaly_benchmarks import RETAIL_FEATURES, alert_threshold, daily_retail, summarize_alerts


class AnomalyBenchmarkTests(unittest.TestCase):
    def test_alert_budget_keeps_ties_at_the_cutoff_unflagged(self):
        scores = np.array([0.10, 0.20, 0.40, 0.40, 0.90])
        threshold = alert_threshold(scores, 0.4)
        self.assertEqual(threshold, 0.40)
        self.assertEqual(summarize_alerts(scores, threshold)["alerts"], 1)
        self.assertEqual(summarize_alerts(np.array([0.4, 0.5]), threshold)["alerts"], 1)

    def test_small_window_and_invalid_scores(self):
        self.assertEqual(alert_threshold(np.array([0.10, 0.20, 0.40]), 0.01), 0.40)
        with self.assertRaises(ValueError):
            alert_threshold(np.array([np.nan]), 0.01)

    def test_daily_retail_uses_source_dates_and_keeps_review_context_separate(self):
        lines = pd.DataFrame({
            "event_time_local": pd.to_datetime(["2011-01-01 09:00", "2011-01-01 13:00", "2011-01-03 09:00"]),
            "amount": [10, -4, 20],
            "review_flag": [False, True, None],
        })
        days = daily_retail(lines)
        self.assertEqual(days["local_date"].dt.day.tolist(), [1, 3])
        self.assertEqual(days.loc[0, RETAIL_FEATURES].tolist(), [2, 10.0, 7.0])
        self.assertEqual(days["review_line_count"].tolist(), [1, 0])
        self.assertNotIn("review_line_count", RETAIL_FEATURES)
