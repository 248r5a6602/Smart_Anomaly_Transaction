import unittest
from decimal import Decimal

import numpy as np
import pandas as pd

from src.retail_forecasting import backtest, calendar_totals, forecast_errors


class RetailForecastTests(unittest.TestCase):
    def test_calendar_preserves_signed_values_and_marks_unobserved_dates(self):
        lines = pd.DataFrame({
            "event_time_local": pd.to_datetime([
                "2011-01-01 18:00", "2011-01-02 10:00", "2011-01-02 16:00", "2011-01-04 09:00"]),
            "amount": [Decimal("5"), Decimal("12.25"), Decimal("-14"), Decimal("8")],
        })
        daily = calendar_totals(lines)
        self.assertEqual(daily.index.strftime("%Y-%m-%d").tolist(), ["2011-01-02", "2011-01-03"])
        self.assertEqual(daily["invoice_line_count"].tolist(), [2, 0])
        self.assertEqual(daily["net_line_value"].tolist(), [-1.75, 0])
        self.assertEqual(daily["observed_lines"].tolist(), [True, False])

    def test_future_values_cannot_change_predictions_at_an_origin(self):
        history = pd.Series(np.arange(42), index=pd.date_range("2011-01-01", periods=42))
        changed = history.copy()
        changed.iloc[28:] = 999
        for method in ["weekday_mean_4_weeks", "same_day_last_week", "trailing_7_day_mean"]:
            original = backtest(history, [28], method)
            altered = backtest(changed, [28], method)
            pd.testing.assert_series_equal(original["forecast"], altered["forecast"])
            self.assertTrue((original["origin"] < original["date"]).all())

    def test_wape_uses_absolute_actuals_and_handles_zero_denominator(self):
        self.assertEqual(forecast_errors(np.array([-5, 5]), np.zeros(2))["wape"], 1)
        self.assertIsNone(forecast_errors(np.zeros(2), np.ones(2))["wape"])
