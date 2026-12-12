"""Fit local unsupervised baselines and score later transactions or retail days."""

import argparse
import json
import pickle
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow
import pyarrow.parquet as pq
import sklearn
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score

from src.fraud_benchmarks import chronological_masks
from src.ingest_transactions import digest
from src.transaction_schema import RECORD_KEY, TRANSACTION_SCHEMA

TASKS = {"credit_card": 0.01, "online_retail_ii": 0.05}
CARD_FEATURES = ["amount", *(f"V{i}" for i in range(1, 29))]
RETAIL_FEATURES = ["line_count", "positive_line_value", "median_absolute_line_value"]


def read_canonical(path, columns):
    file = pq.ParquetFile(path)
    if not file.schema_arrow.equals(TRANSACTION_SCHEMA, check_metadata=True):
        raise ValueError("Expected the M3 canonical schema")
    return file.read(columns=columns).to_pandas()


def credit_card(root):
    canonical = root / "credit_card_raw.parquet"
    features = root / "credit_card_raw_features.parquet"
    base = read_canonical(canonical, [*RECORD_KEY, "event_offset", "amount", "is_fraud"])
    source_features = [f"raw_{name}" for name in CARD_FEATURES[1:]]
    raw = pq.read_table(features, columns=[*RECORD_KEY, *source_features]).to_pandas()
    if not base[list(RECORD_KEY)].equals(raw[list(RECORD_KEY)]):
        raise ValueError("Credit Card feature keys do not align")
    predictors = raw[source_features].astype("float64")
    predictors.columns = CARD_FEATURES[1:]
    predictors.insert(0, "amount", base["amount"].astype("float64"))
    if base[["event_offset", "is_fraud"]].isna().any().any():
        raise ValueError("The offline Credit Card check requires known offsets and labels")
    if not np.isfinite(base["event_offset"].to_numpy()).all():
        raise ValueError("Credit Card offsets must be finite")
    metadata = base[["source_record_id", "event_offset", "is_fraud"]]
    return predictors, base["event_offset"].to_numpy(), metadata, [canonical, features]


def daily_retail(lines):
    """Aggregate active source-local dates and retain review counts only for context."""
    if lines[["event_time_local", "amount"]].isna().any().any():
        raise ValueError("The Retail daily baseline requires known dates and line amounts")
    amounts = lines["amount"].astype("float64")
    days = pd.DataFrame({
        "local_date": lines["event_time_local"].dt.normalize(),
        "value": amounts,
        "positive_value": amounts.clip(lower=0),
        "absolute_value": amounts.abs(),
        "review_flag": lines["review_flag"].eq(True),
    })
    return days.groupby("local_date", sort=True, as_index=False).agg(
        line_count=("value", "size"),
        positive_line_value=("positive_value", "sum"),
        median_absolute_line_value=("absolute_value", "median"),
        review_line_count=("review_flag", "sum"),
    )


def online_retail_ii(root):
    canonical = root / "online_retail_ii_raw.parquet"
    lines = read_canonical(canonical, ["event_time_local", "amount", "review_flag"])
    daily = daily_retail(lines)
    order = (daily["local_date"] - daily["local_date"].min()).dt.days.to_numpy()
    return daily[RETAIL_FEATURES], order, daily, [canonical]


def alert_threshold(scores, target):
    """Select a validation cutoff with at most the requested fraction strictly above it."""
    if not 0 < target < 1 or len(scores) == 0 or not np.isfinite(scores).all():
        raise ValueError("Expected a nonempty finite score vector and an alert fraction between 0 and 1")
    max_alerts = int(len(scores) * target)
    return float(np.partition(scores, len(scores) - max_alerts - 1)[len(scores) - max_alerts - 1])


def summarize_alerts(scores, threshold):
    flags = scores > threshold
    return {"rows": len(scores), "alerts": int(flags.sum()), "alert_rate": float(flags.mean())}


def run(source, root, output):
    loader = credit_card if source == "credit_card" else online_retail_ii
    features, offsets, metadata, inputs = loader(root)
    if not np.isfinite(features.to_numpy()).all():
        raise ValueError("Anomaly features must be finite")
    fit, validation, test = chronological_masks(offsets)
    model = IsolationForest(n_estimators=100, max_samples=min(512, int(fit.sum())), random_state=42, n_jobs=1)
    model.fit(features.loc[fit])
    validation_scores = -model.score_samples(features.loc[validation])
    threshold = alert_threshold(validation_scores, TASKS[source])
    scores = -model.score_samples(features.loc[test])
    holdout = metadata.loc[test].copy()
    holdout["anomaly_score"] = scores
    holdout["flagged"] = scores > threshold
    report = {
        "source": source, "detector": "isolation_forest", "features": list(features.columns),
        "model_settings": {"trees": model.n_estimators, "rows_per_tree": model.max_samples_, "random_state": 42},
        "input_sha256": {path.name: digest(path) for path in inputs},
        "target_validation_alert_rate": TASKS[source], "threshold": threshold,
        "score_direction": "higher is more unusual; alert when score > threshold",
        "splits": {
            name: {"rows": int(mask.sum()), "offset_min": float(offsets[mask].min()),
                   "offset_max": float(offsets[mask].max())}
            for name, mask in zip(("fit", "validation", "test"), (fit, validation, test))
        },
        "validation": summarize_alerts(validation_scores, threshold),
        "test": summarize_alerts(scores, threshold),
        "versions": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                     "pyarrow": pyarrow.__version__, "scikit_learn": sklearn.__version__},
    }
    if source == "credit_card":
        labels = holdout["is_fraud"].astype(bool)
        flagged = holdout["flagged"]
        positive_alerts = int((labels & flagged).sum())
        report["retrospective_fraud_overlap"] = {
            "label_positives": int(labels.sum()), "positive_labels_flagged": positive_alerts,
            "average_precision_against_fraud_labels": float(average_precision_score(labels, scores)) if labels.any() else None,
        }
    else:
        top_days = holdout.loc[holdout["flagged"]].nlargest(5, "anomaly_score").copy()
        top_days["local_date"] = top_days["local_date"].dt.strftime("%Y-%m-%d")
        report["retail_context"] = {
            "first_observed_date": metadata["local_date"].min().date().isoformat(),
            "last_observed_date": metadata["local_date"].max().date().isoformat(),
            "active_dates": len(metadata),
            "holdout_start": holdout["local_date"].min().date().isoformat(),
            "holdout_end": holdout["local_date"].max().date().isoformat(),
            "fit_feature_medians": features.loc[fit].median().to_dict(),
            "highest_scoring_flagged_days": top_days.to_dict(orient="records"),
        }
    output.mkdir(parents=True, exist_ok=False)
    holdout.to_parquet(output / "holdout_scores.parquet", index=False)
    with (output / "model.pkl").open("wb") as stream:
        pickle.dump(model, stream)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=TASKS)
    parser.add_argument("--input", type=Path, default=Path("data/processed/m3-verified"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    run(args.source, args.input, args.output)
