# System walkthrough

## Follow a case from data to decision

| Stage | Input and output | Boundary |
|---|---|---|
| Ingest | The four adapters turn heterogeneous source files into a canonical table, source-specific features and a provenance manifest. | Preserve the source and partition. IEEE test labels are unknown. Retail returns and cancellations supply review context. |
| Train and evaluate | Separate fraud and anomaly pipelines fit on their training data, select cutoffs on validation data and report held-out outcomes. Retail forecasting advances in weekly steps. | The Credit Card classifier uses a stratified split. The PaySim and IEEE benchmarks use chronological splits. Each reported metric belongs to its own evaluation population. |
| Explain | Tree paths or logistic coefficients explain selected fraud scores. Feature substitutions probe anomaly sensitivity. Four historical weekday observations reconstruct each forecast. | Attributions describe model behavior. The source files cannot establish why a customer acted. |
| Serve | One API loads trusted fitted artifacts, scores validated requests and exposes saved reports and forecasts. The browser uses that same API. | Offline training and online scoring have separate entry points. Runtime inputs cannot select a model file path. |
| Review | The queue surfaces selected flagged cases. An analyst inspects the evidence and records a decision. SQLite stores workflow history apart from the fitted models and their historical labels. | A new score in the scoring tool is a what-if calculation. The queue is a curated historical sample. |

## Interpreting results during a review

**Fraud classification.** Each source has its own cutoff and class balance. Credit Card had 95 positive examples in the held-out split. Its precision was 95.89% and recall 73.68%. PaySim precision was 95.85% and recall 17.39%. IEEE precision was 14.37% and recall 25.32%. Those differences matter when estimating analyst workload and missed cases. The report for each run contains the confusion matrix counts or corresponding test metrics.

**Anomaly detection.** The credit-card anomaly detector flagged 415 of 56,961 held-out transactions. Of 75 retrospectively labelled frauds, 36 fell among those alerts. For retail, the detector flagged 37 of 120 active holdout days after flagging 6 of 121 validation days. That change in alert volume is an operational finding worth investigating. The retailer has no labelled anomaly outcomes with which to measure accuracy.

**Forecasting.** The retail model predicts recorded lines and net line value in source units. On eight held-out weeks, mean absolute error was approximately 637 lines and 10,615 source units per day. A client could use these measures to discuss workload and activity. The project has no conversion from lines to staffing, profit, or settled payment volume.

## Release and operating boundaries

Each extracted release starts with a fresh queue. Review decisions live in `var/reviews.sqlite3` by default. Back up that state separately when upgrading. On a local NTFS disk, the following commands create a consistent snapshot, restore it under a new name and start the API against the restored state. Stop the old server before the last command, then open its dashboard address. Choose new destination paths for every snapshot and restore.

```powershell
python tools/review_store.py var/reviews.sqlite3 backups/review-001.sqlite3
python tools/review_store.py backups/review-001.sqlite3 recovered/var/reviews.sqlite3
python -m src.local_api --state-dir recovered/var --port 8000
```

The recovery test writes a decision, makes a snapshot, changes the live decision and restores the snapshot. It checks the old history in the restored copy and the new history in the original. Keep analyst notes and their backups private.

The cloud implementation targets a private, single-host pilot. A live deployment would need authorized infrastructure, a tested image build, a startup and restore drill, and verification of the private access path and alarms. A public multi-user service would additionally require user identities and roles, case ownership, audit attribution, backup objectives, representative traffic and latency tests, and model monitoring on new labelled data. These are acceptance gates for extending this pilot into a customer-facing service.
