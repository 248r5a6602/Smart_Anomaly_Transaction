"""Explain individual predictions from the local M1, M4, M5 and M6 runs."""

import argparse
import json
import math
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier

from src.anomaly_benchmarks import credit_card, online_retail_ii
from src.fraud_benchmarks import FEATURES, chronological_masks, load_partition
from src.ingest_transactions import digest
from src.train_cc import features


def original_feature_names(transformer, width):
    """Map outputs back to the original fields for the project's transformers."""
    names = [None] * width
    inputs = list(transformer.feature_names_in_)
    for group, _, columns in transformer.transformers_:
        output_slice = transformer.output_indices_[group]
        size = output_slice.stop - output_slice.start
        if not size:
            continue
        originals = [item if isinstance(item, str) else inputs[item] for item in columns]
        if len(originals) == 1:
            originals *= size
        if len(originals) != size:
            raise ValueError(f"Unsupported feature expansion in {group}")
        names[output_slice] = originals
    if any(name is None for name in names):
        raise ValueError("Could not recover every transformed feature name")
    return names


def tree_contributions(estimator, values):
    tree = estimator.tree_
    counts = tree.value[:, 0, :]
    probabilities = counts[:, 1] / counts.sum(axis=1)
    contributions = np.zeros(len(values))
    parent = 0
    while tree.children_left[parent] != tree.children_right[parent]:
        feature = tree.feature[parent]
        child = tree.children_left[parent] if values[feature] <= tree.threshold[parent] else tree.children_right[parent]
        contributions[feature] += probabilities[child] - probabilities[parent]
        parent = child
    return float(probabilities[0]), contributions


def explain_fraud(model, row):
    transformer, estimator = model.steps[0][1], model.steps[-1][1]
    transformed = transformer.transform(row)
    if hasattr(transformed, "toarray"):
        transformed = transformed.toarray()
    values = np.asarray(transformed[0])
    names = original_feature_names(transformer, len(values))
    if isinstance(estimator, LogisticRegression):
        baseline = float(estimator.intercept_[0])
        contributions = values * estimator.coef_[0]
        scale = "log_odds"
    elif isinstance(estimator, (DecisionTreeClassifier, RandomForestClassifier)):
        trees = estimator.estimators_ if isinstance(estimator, RandomForestClassifier) else [estimator]
        pieces = [tree_contributions(tree, values.astype(np.float32)) for tree in trees]
        baseline = float(np.mean([item[0] for item in pieces]))
        contributions = np.mean([item[1] for item in pieces], axis=0)
        scale = "model_score"
    else:
        raise ValueError(f"Unsupported estimator {type(estimator).__name__}")
    grouped = dict.fromkeys(names, 0.0)
    for name, value in zip(names, contributions):
        grouped[name] += float(value)
    total = baseline + math.fsum(grouped.values())
    reconstructed = float(expit(total)) if scale == "log_odds" else total
    score = float(model.predict_proba(row)[0, 1])
    if not math.isclose(score, reconstructed, abs_tol=1e-10, rel_tol=0):
        raise ValueError("Fraud explanation failed to reconstruct the saved model score")
    ordered = sorted(grouped.items(), key=lambda item: abs(item[1]), reverse=True)
    return {"scale": scale, "base_value": baseline, "model_score": score,
            "reconstructed_score": reconstructed, "feature_contributions": dict(ordered)}


def cases(frame, labels, model, threshold):
    scores = model.predict_proba(frame)[:, 1]
    predicted = scores >= threshold
    results = []
    for name, mask in (("correct_alert", predicted & (labels == 1)),
                       ("false_alert", predicted & (labels == 0)),
                       ("missed_fraud", ~predicted & (labels == 1))):
        eligible = np.flatnonzero(mask)
        if not len(eligible):
            continue
        pos = eligible[np.argmin(np.abs(scores[eligible] - threshold))]
        results.append({"case": name, "observed_fraud": bool(labels[pos]), "alert_threshold": threshold,
                        **explain_fraud(model, frame.iloc[[pos]])})
    return results


def load_model(run):
    with (run / "model.pkl").open("rb") as stream:
        return pickle.load(stream)


def load_report(run):
    return json.loads((run / "report.json").read_text(encoding="utf-8"))


def check_hashes(report, paths):
    if report["input_sha256"] != {path.name: digest(path) for path in paths}:
        raise ValueError("Inputs differ from the recorded model run")


def anomaly_examples(root, run, loader):
    frame, offsets, metadata, paths = loader(root)
    report = load_report(run)
    check_hashes(report, paths)
    fit, _, test = chronological_masks(offsets)
    median = frame.loc[fit].median()
    holdout = frame.loc[test]
    saved = pd.read_parquet(run / "holdout_scores.parquet")
    key = "source_record_id" if "source_record_id" in metadata else "local_date"
    if not metadata.loc[test, key].reset_index(drop=True).equals(saved[key]):
        raise ValueError("Anomaly holdout rows do not match saved scores")
    model = load_model(run)
    scores = saved["anomaly_score"].to_numpy()
    threshold = report["threshold"]
    examples = []
    for label, candidates in (("highest_flagged", np.flatnonzero(scores > threshold)),
                              ("closest_below_cutoff", np.flatnonzero(scores <= threshold))):
        if not len(candidates):
            continue
        pos = candidates[np.argmax(scores[candidates])]
        row = holdout.iloc[[pos]]
        replacements = pd.concat([row] * len(frame.columns), ignore_index=True)
        for i, name in enumerate(frame.columns):
            replacements.loc[i, name] = median[name]
        score = float(-model.score_samples(row)[0])
        if not math.isclose(score, scores[pos], rel_tol=0, abs_tol=1e-12):
            raise ValueError("Saved anomaly case score does not match the model")
        other_scores = -model.score_samples(replacements)
        effects = [{"feature": name, "score_with_feature_at_fit_median": float(other),
                    "original_minus_replacement_score": float(score - other)}
                   for name, other in zip(frame.columns, other_scores)]
        example = {"case": label, "score": score, "alert_threshold": threshold,
                   "sensitivity": sorted(effects, key=lambda item: abs(item["original_minus_replacement_score"]),
                                         reverse=True)}
        if key == "local_date":
            example["local_date"] = saved.loc[pos, key].date().isoformat()
            example["observed_features"] = row.iloc[0].to_dict()
            example["fit_feature_medians"] = median.to_dict()
        examples.append(example)
    return examples


def forecast_breakdowns(run):
    history = pd.read_csv(run / "daily_history.csv", index_col="date", parse_dates=["date"])
    forecasts = pd.read_csv(run / "seven_day_forecast.csv", parse_dates=["date", "as_of"])
    report = load_report(run)
    rows = []
    for forecast in forecasts.itertuples(index=False):
        if report["targets"][forecast.target]["selected_method"] != "weekday_mean_4_weeks":
            raise ValueError("Expected the M6 four-week weekday mean")
        past = [forecast.date - pd.Timedelta(days=7 * week) for week in range(1, 5)]
        if max(past) > forecast.as_of:
            raise ValueError("Forecast explanation refers to data beyond its origin")
        values = history.loc[past, forecast.target]
        reconstructed = float(values.mean())
        if not math.isclose(reconstructed, forecast.forecast, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError("Forecast explanation does not match the saved forecast")
        rows.append({"date": forecast.date.date().isoformat(), "target": forecast.target,
                     "as_of": forecast.as_of.date().isoformat(), "forecast": reconstructed,
                     "prior_same_weekdays": [{"date": date.date().isoformat(), "value": float(value)}
                                             for date, value in values.items()]})
    return rows


def main(output):
    runs = Path("models/runs")
    canonical = Path("data/processed/m3-verified")
    first = runs / "m1-first"
    test_path = Path("data/processed/m1/cc_test.parquet")
    card_report = load_report(first)
    if card_report["test_sha256"] != digest(test_path):
        raise ValueError("Credit Card M1 test data differs from the saved run")
    frame, labels = features(pd.read_parquet(test_path))
    fraud = {"credit_card": cases(frame, labels.to_numpy(), load_model(first), card_report["test"]["threshold"])}
    for source, slug in (("ieee_cis", "ieee"), ("paysim", "paysim")):
        run = runs / f"m4-{slug}"
        report = load_report(run)
        frame, offsets, labels, paths = load_partition(canonical, source)
        check_hashes(report, paths)
        test = chronological_masks(offsets)[2]
        fraud[source] = cases(frame.loc[test, FEATURES], labels[test], load_model(run), report["test"]["threshold"])
        del frame, offsets, labels, test
    artifact = {
        "fraud_case_selection": "closest to the cutoff within each observed outcome; examples are illustrative",
        "fraud": fraud,
        "anomaly_sensitivity": {
            "credit_card": anomaly_examples(canonical, runs / "m5-credit-card-verified", credit_card),
            "online_retail_ii": anomaly_examples(canonical, runs / "m5-retail-verified", online_retail_ii),
        },
        "forecast": forecast_breakdowns(runs / "m6-retail"),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(artifact, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(f"Verified {sum(map(len, fraud.values()))} fraud, "
          f"{sum(map(len, artifact['anomaly_sensitivity'].values()))} anomaly, "
          f"and {len(artifact['forecast'])} forecast explanations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    main(parser.parse_args().output)
