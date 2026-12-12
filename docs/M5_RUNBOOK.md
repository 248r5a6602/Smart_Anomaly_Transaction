# M5 anomaly detection

This milestone adds two local Isolation Forest baselines. Credit Card scores individual transactions from amount and anonymized features V1–V28. Online Retail II scores active source-local dates using the number of invoice lines, total positive line value and median absolute line value. A date with no observed transactions is outside this Retail analysis.

Both runs use roughly 60% of observations for fitting, 20% for setting the score cutoff and 20% for holdout evaluation. The split is chronological, with identical timestamps or offsets kept together. The alert budget was set to 1% of validation transactions for Credit Card and 5% of validation days for Retail. Scores strictly above the cutoff trigger an alert. The same cutoff is applied to the holdout, where the alert rate can change.

```powershell
python -m unittest discover -s tests -v
python -m src.anomaly_benchmarks --source credit_card --output models/runs/m5-credit-card-new
python -m src.anomaly_benchmarks --source online_retail_ii --output models/runs/m5-retail-new
```

Run from the repository root after M3. The default input is `data/processed/m3-verified`. Each new output directory contains the fitted model, scored holdout observations and a JSON report with feature names, source hashes, score cutoff and observations about the holdout. The Retail JSON also includes the highest-scoring flagged dates with observed feature values and fit medians for comparison. Load only model files produced by a trusted local run.

Credit Card fraud labels are used after scoring to measure overlap with the alerts. This repeats analysis on the same historical dataset as M1 with a different split, so treat it as a retrospective check. Retail review flags are contextual counts and were excluded from model fitting and cutoff selection. Retail has no anomaly ground truth, and a higher alert rate can reflect seasonality, shifts in the amount or volume of transactions, or incomplete period coverage. The daily baseline does not model those effects. Its monetary summaries use the workbook's native units.
