# Smart Anomaly & Forecasting Platform for E-commerce and Fintech

A local analyst workspace for scoring transactions, investigating unusual retail days and forecasting invoice activity. Four dataset adapters share a schema while each model keeps its own inputs, evaluation unit and decision threshold.

## Results

| Evaluation | Held-out result |
|---|---|
| Credit Card random forest, 56,746 transactions | 0.9344 ROC-AUC and 0.8149 average precision |
| IEEE-CIS XGBoost challenger, 118,108 transactions | 0.7509 ROC-AUC, 37.55% recall and 9,037 false positives. The served logistic baseline achieved 25.32% recall and 6,133 false positives. |
| Retail seven-day invoice-line forecast, eight holdout weeks | 24.91% WAPE for the four-week weekday average, 33.42% for LSTM and 31.62% for BiRNN |

The [aggregate evidence](evidence/) records these runs and the ingestion of 8,812,029 records. The historical datasets include simulated mobile-money transfers and retail invoice lines. They represent independent populations.

## Run locally

Use the tested Python 3.8.10 environment and the dependencies in `requirements.txt`. Run `python -m unittest discover -s tests -v`. The saved-model integration test requires local artifacts. The optional challenger benchmark also requires XGBoost 2.1.4.

This source distribution omits datasets, trained models and private review records. To run the dashboard, restore the trusted M10 handover's `models/runs/` tree into the project or reproduce the expected runs with the [milestone guides](docs/). Start `python -m src.local_api --port 8000` and open `http://127.0.0.1:8000/dashboard`.

Operations accepts individual records and small CSV batches. Flagged submissions enter a SQLite-backed review queue. Retail explanations decompose the difference from a training-median day into exact Shapley contributions. Large IEEE competition CSVs can be scored separately using `python -m src.score_ieee_file INPUT.csv OUTPUT.csv`. Competition labels are unavailable.

The [cloud guide](infra/README.md) covers the Docker definition, private S3 release storage, EC2 serving, access controls and monitoring. The [Batch guide](infra/batch/README.md) covers optional Fargate ingestion. Infrastructure checks ran offline. Container execution and live AWS deployment remain unverified.
