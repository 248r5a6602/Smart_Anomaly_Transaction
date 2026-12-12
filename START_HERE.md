# Smart Anomaly & Forecasting Platform for E-commerce and Fintech

## Open the dashboard on Windows

1. Extract the entire M10 ZIP to a writable folder. You can use a new folder for each demo.
2. Double-click **START_DASHBOARD.cmd**. Keep its window open while you use the dashboard. It opens the local address in your browser after the five models have loaded. If the browser stays closed, copy the address printed in the window.
3. To stop, press **Ctrl+C** in that window. Reopening the launcher from the same folder brings back your saved review decisions.

The release uses the CPU and the Python environment already used by this project on this computer. It contains the fitted models, forecast, explanations and reports. Raw datasets are needed for retraining only. The launcher checks the packaged files for accidental changes before starting. Only open a release from a trusted source because the models are serialized Python objects.

**Troubleshooting.** A blank or disconnected browser after closing the window means the local server has stopped. Run the launcher again. If port 8000 is occupied, the launcher uses another free port and prints its address. If Python or a package is missing, use the environment in the table below. On a different machine, supply compatible Python and wheels through your approved setup process. The ZIP contains neither a Python installer nor a wheel cache. For a terminal-only launch, run `python -m src.local_api --port 8000` from the extracted directory, then visit `http://127.0.0.1:8000/dashboard`.

| Verified local environment | Version |
|---|---|
| Python on Windows x64 | 3.8.10 |
| scikit-learn / NumPy / SciPy | 1.3.2 / 1.24.4 / 1.10.1 |
| pandas / PyArrow / openpyxl | 2.0.3 / 17.0.0 / 3.1.5 |
| joblib / threadpoolctl | 1.4.2 / 3.5.0 |

## A five-minute client demonstration

**New record intake.** Open **Score new records** on Operations, select a model and edit the example or choose a CSV with matching columns. Click **Score and save**. The local journal stores scores and flags, and flagged records join the review queue. The ID identifies a record within one model and source. Repeating the same ID and inputs leaves a single record. Reusing it for changed inputs returns a conflict. A malformed row rejects the whole upload. The performance page remains a what-if scoring tool.

For larger IEEE transaction files run `python -m src.score_ieee_file data/raw/ieee-fraud-detection/test_transaction.csv predictions.csv` from the working project. This writes scores to a new local CSV and keeps bulk results separate from the analyst queue. The tool reads TransactionID, TransactionAmt and ProductCD. Identity-only and sample submission files lack these model inputs.

1. **Start with a decision.** Open the operations queue. It contains selected historical examples from independent datasets. Its counts describe the examples in the queue. They cannot estimate how frequently customers experience fraud.
2. **Inspect a case.** Open the Retail day for 9 December 2011. Its anomaly score is approximately 0.7020 and its model cutoff is 0.5166. Look at the feature sensitivity before deciding what to investigate. A large change in the score when a feature is replaced tells you the model is sensitive to that feature. It does not establish the cause of the unusual day.
3. **Record your review.** Change the case status, save your decision, then reload the page. Your decision is local to this copy. It does not change a fraud label, block a payment or retrain a model.
4. **Plan for activity.** Open the retail outlook. The historical example spans 9–15 December 2011. Switch between recorded invoice-line count and signed net line value. The forecast uses the four preceding observations for the same weekday. The holdout error was 24.91% WAPE for line count and 24.06% for value. Both forecasts ran low on average. The example week has no complete seven-day actuals in the archive.
5. **Show the evidence.** Inspect the model performance view. For example, the PaySim model caught about 17 of every 100 labelled frauds at its selected threshold on the holdout, despite precision near 96%. An analyst should understand that trade-off before using the score in a payment decision.

## What is unified

Four source adapters produce a common schema, including source and partition, key, amount, time semantics and nullable labels. Each model retains its own features, cutoff and evaluation unit. The analyst uses one interface to investigate a credit-card transaction or a retail day. A shared score scale, shared customers and cross-source payment IDs have no supporting evidence here.

| Discipline | What you can demonstrate | Evidence in this release |
|---|---|---|
| Data engineering | Four adapters ingested 8,812,029 records across five source partitions. Source-specific feature tables complement the common schema. | `docs/DATA_DICTIONARY.md`, `evidence/ingestion_manifest.json`, M3 runbook |
| AI/ML | Three fraud classifiers, two anomaly detectors, retail forecasts and explanations. Models and thresholds were selected using validation data. | `models/runs`, M1 and M4–M7 runbooks, interactive scoring |
| Software architecture | Versioned API, browser dashboard, persisted analyst decisions, input validation, automated integration tests. | `src`, `dashboard`, `tests` |
| Cloud architecture | A container definition and AWS infrastructure as code for a private pilot. See the infrastructure guide for prerequisites, storage, access, monitoring, recovery and verification scope. | `Dockerfile`, `infra` |

Read the [system walkthrough](docs/M10_SYSTEM.md), [cloud implementation guide](infra/README.md), [batch ingestion guide](infra/batch/README.md) and [release verification record](docs/M10_VERIFICATION.md) for the evidence behind these claims.

## Scope of the handover

The runnable release is for a historical, single-analyst pilot. The four datasets cover anonymized card transactions, IEEE e-commerce transactions, simulated mobile money and retail invoice lines. UPI support, live payment ingestion, automated blocking and multi-tenant operations would require additional integration and validation. Retail has no confirmed fraud ground truth. Scores identify cases worth reviewing.

The package includes the application, analysis source, tests, milestone runbooks and selected model outputs. The original raw and row-level processed files remain in the existing project working copy. For a fresh training run, place your authorized inputs under `data/raw` and follow the milestone runbooks in order. Read the M1 verification alongside the original M1 runbook for the subsequent real-data result.

**Release acceptance.** Review a case, save a decision, reopen the page and walk through the forecast. Then review the infrastructure guide and the M10 verification record. GitHub publication requires a separate decision about source files, model artifacts and dataset redistribution rights. The M10 package is for your local review.
