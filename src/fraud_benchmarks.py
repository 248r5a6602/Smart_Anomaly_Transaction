"""Train and evaluate source-specific fraud baselines on chronological splits."""

import argparse
import json
import pickle
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow
import pyarrow.compute as pc
import pyarrow.parquet as pq
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, confusion_matrix, precision_recall_curve, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier

from src.ingest_transactions import digest
from src.transaction_schema import RECORD_KEY, TRANSACTION_SCHEMA

CONFIG = {"paysim": ("paysim_raw", "raw_type"), "ieee_cis": ("ieee_cis_train", "raw_ProductCD")}
FEATURES = ["amount", "transaction_category"]


def load_partition(root, source):
    stem, category_field = CONFIG[source]
    canonical_path = root / f"{stem}.parquet"
    features_path = root / f"{stem}_features.parquet"
    canonical, features = pq.ParquetFile(canonical_path), pq.ParquetFile(features_path)
    if not canonical.schema_arrow.equals(TRANSACTION_SCHEMA, check_metadata=True):
        raise ValueError("Unsupported canonical schema")
    count = canonical.metadata.num_rows
    if count != features.metadata.num_rows or canonical.metadata.num_row_groups != features.metadata.num_row_groups:
        raise ValueError("Canonical and feature files are not aligned")

    amounts = np.empty(count)
    offsets = np.empty(count)
    labels = np.empty(count, dtype=np.int8)
    category = np.empty(count, dtype=object)
    start = 0
    for group in range(canonical.metadata.num_row_groups):
        base = canonical.read_row_group(group, columns=[*RECORD_KEY, "amount", "event_offset", "is_fraud"])
        raw = features.read_row_group(group, columns=[*RECORD_KEY, category_field])
        if not base.select(RECORD_KEY).equals(raw.select(RECORD_KEY)):
            raise ValueError("Canonical and feature keys differ")
        if any(base[name].null_count for name in ("amount", "event_offset", "is_fraud")):
            raise ValueError("Benchmark input requires known amounts, offsets and fraud labels")
        end = start + base.num_rows
        amounts[start:end] = pc.cast(base["amount"], "float64").to_numpy()
        offsets[start:end] = base["event_offset"].to_numpy()
        labels[start:end] = pc.cast(base["is_fraud"], "int8").to_numpy()
        category[start:end] = raw[category_field].to_numpy()
        start = end
    if not np.isfinite(amounts).all() or (amounts < 0).any() or not np.isfinite(offsets).all():
        raise ValueError("Benchmark input requires finite amounts and offsets, and nonnegative amounts")
    frame = pd.DataFrame({"amount": amounts, "transaction_category": category}, copy=False)
    return frame, offsets, labels, (canonical_path, features_path)


def chronological_masks(offsets):
    times, counts = np.unique(offsets, return_counts=True)
    cumulative = counts.cumsum()
    indices = np.searchsorted(cumulative, [0.6 * len(offsets), 0.8 * len(offsets)])
    if len(times) < 3 or indices[0] == indices[1] or indices[1] >= len(times) - 1:
        raise ValueError("Unable to form three disjoint chronological windows")
    fit_end, validation_end = times[indices]
    return offsets <= fit_end, (offsets > fit_end) & (offsets <= validation_end), offsets > validation_end


def candidates():
    estimators = {
        "logistic_regression": LogisticRegression(class_weight="balanced", max_iter=200, random_state=42),
        "decision_tree": DecisionTreeClassifier(class_weight="balanced", max_depth=6,
                                                min_samples_leaf=100, random_state=42),
    }
    for name, estimator in estimators.items():
        preprocessing = ColumnTransformer([
            ("amount", make_pipeline(FunctionTransformer(np.log1p), StandardScaler()), ["amount"]),
            ("category", OneHotEncoder(handle_unknown="ignore", min_frequency=50), ["transaction_category"]),
        ], sparse_threshold=1.0)
        yield name, make_pipeline(preprocessing, estimator)


def choose_threshold(y, scores):
    precision, recall, thresholds = precision_recall_curve(y, scores)
    total = precision[:-1] + recall[:-1]
    f1 = np.divide(2 * precision[:-1] * recall[:-1], total, out=np.zeros_like(total), where=total > 0)
    # On an F1 tie choose the higher threshold to reduce the alert load.
    return float(thresholds[np.flatnonzero(f1 == f1.max())[-1]])


def evaluate(y, scores, threshold):
    tn, fp, fn, tp = map(int, confusion_matrix(y, scores >= threshold, labels=[0, 1]).ravel())
    return {
        "average_precision": float(average_precision_score(y, scores)),
        "roc_auc": float(roc_auc_score(y, scores)),
        "threshold": threshold,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn),
        "f1": 2 * tp / (2 * tp + fp + fn),
        "true_negative": tn, "false_positive": fp, "false_negative": fn, "true_positive": tp,
    }


def run(source, root, output):
    frame, offsets, labels, inputs = load_partition(root, source)
    masks = chronological_masks(offsets)
    splits = {}
    for name, mask in zip(("fit", "validation", "test"), masks):
        count, positives = int(mask.sum()), int(labels[mask].sum())
        if not 0 < positives < count:
            raise ValueError(f"{name} window must contain both labels")
        splits[name] = {"rows": count, "positive_labels": positives, "prevalence": positives / count,
                        "offset_min": float(offsets[mask].min()), "offset_max": float(offsets[mask].max())}
    fit, validation, test = masks
    fit_x, fit_y = frame.loc[fit, FEATURES], labels[fit]
    val_x, val_y = frame.loc[validation, FEATURES], labels[validation]
    validation_results = {}
    selected_model = None
    selected_name = None
    for name, model in candidates():
        print(f"{source}: fitting {name}", flush=True)
        model.fit(fit_x, fit_y)
        scores = model.predict_proba(val_x)[:, 1]
        result = evaluate(val_y, scores, choose_threshold(val_y, scores))
        validation_results[name] = result
        if selected_name is None or result["average_precision"] > validation_results[selected_name]["average_precision"]:
            selected_name, selected_model = name, model
    threshold = validation_results[selected_name]["threshold"]
    test_scores = selected_model.predict_proba(frame.loc[test, FEATURES])[:, 1]
    report = {
        "source": source, "input_sha256": {path.name: digest(path) for path in inputs},
        "feature_columns": FEATURES, "source_category_column": CONFIG[source][1],
        "split_policy": "60/20/20 by row count, ties kept together at chronological boundaries",
        "selection_policy": "highest validation average precision; threshold maximizes validation F1",
        "splits": splits, "validation": validation_results, "selected_model": selected_name,
        "test": evaluate(labels[test], test_scores, threshold),
        "versions": {"python": platform.python_version(), "pandas": pd.__version__,
                     "pyarrow": pyarrow.__version__, "numpy": np.__version__, "sklearn": sklearn.__version__},
    }
    output.mkdir(parents=True, exist_ok=False)
    with (output / "model.pkl").open("wb") as stream:
        pickle.dump(selected_model, stream)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=CONFIG, required=True)
    parser.add_argument("--input", type=Path, default=Path("data/processed/m3-verified"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    run(args.source, args.input, args.output)
