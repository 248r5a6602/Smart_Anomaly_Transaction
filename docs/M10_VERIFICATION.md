# M10 release verification · 12 December 2026

| Check | Result and scope |
|---|---|
| Local application | 32 automated tests passed. Coverage includes five model routes, the historical forecast, input validation, case history, concurrent review conflicts, and a backup/restore drill. |
| Analyst experience | Browser checks covered eight historical cases from four sources, source filtering, saving a review, reopening history and persistence after reload. Desktop and 390-pixel mobile layouts were inspected. |
| Numerical consistency | The Retail example scored 0.7020 against its 0.5166 cutoff. The forecast selector displayed the recent seven actuals, seven forecasts and 24.06% historical holdout WAPE for net line value. |
| Serving infrastructure | Both serving templates were parsed offline, references checked, bootstrap shell syntax checked, and allowed image inputs staged independently. That staged application loaded five models, 14 forecasts and 112 backtest rows. |
| Batch infrastructure | Local checks exercised the Credit Card worker, interrupted publication, retry, repeated submission and a conflicting run ID using a stand-in for S3. A separate run used all 284,807 supplied Credit Card records, verified 492 positive labels and zero rejected rows, and matched both M3 Parquet files byte for byte. Repeat the full-data comparison in the original working copy with `python infra/batch/check_full_dataset.py`. |
| Deployment boundary | Docker was unavailable. Image builds, AWS provisioning, IAM enforcement, cloud throughput, notifications and cloud recovery have no live verification. The private serving design uses one host. The optional Batch job implements Credit Card ingestion. All four source adapters run locally. |

For repeatable checks from the extracted package, run `START_DASHBOARD.cmd --check`, `python -m unittest discover -s tests -v`, `python infra/check_offline.py` and `python -m infra.batch.check_offline`. Infrastructure checks require PyYAML. The release manifest records the SHA-256 of each packaged input. Training data, private conversation records and local analyst decisions are excluded.
