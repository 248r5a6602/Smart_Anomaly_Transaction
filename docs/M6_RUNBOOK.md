# M6 Retail forecasting

This milestone forecasts daily invoice-line count and signed net line value using the canonical Online Retail II export from M3. Invoice lines can share an invoice number. Net line value sums recorded positive and negative line values in the workbook's native units. It is a dataset measure rather than an accounting revenue figure.

Records are grouped by source-local calendar date. Interior dates with zero observed rows receive zero recorded count and value, with `observed_lines=false`. This models absence of recorded activity and leaves store closure and missing coverage unresolved. The first and last observed dates are excluded as a precaution against partial boundaries. All interior records are retained, including days flagged by M5.

The candidates are last week's same weekday, the mean of the last four matching weekdays, and the trailing seven-day mean. Each forecast predicts the next seven calendar days. Eight consecutive validation weeks select the method for each target by mean absolute error. Eight subsequent weeks measure error. The forecast advances weekly and can use observations from previous completed weeks. Each forecast uses values available through its own origin date.

```powershell
python -m unittest discover -s tests -v
python -m src.retail_forecasting --output models/runs/m6-retail-new
```

Run from the project root with the M3 data in `data/processed/m3-verified`, or pass `--input` to point to the canonical Retail Parquet file. A new run directory contains the daily history, holdout predictions, historical seven-day example, and JSON report. WAPE divides the sum of absolute errors by the sum of absolute actuals, with an undefined result for an all-zero denominator. Negative mean error indicates the forecasts were low on average. The historical example extends from the last eligible training-history date and is separate from measured backtest results.
