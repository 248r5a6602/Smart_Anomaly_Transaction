"""Offline challenger benchmarks. Run from the working repository with XGBoost 2.1.4."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from xgboost import DMatrix, XGBClassifier

from src.fraud_benchmarks import chronological_masks, choose_threshold, evaluate, load_partition


def benchmark_fraud(out):
    frame, times, labels, _ = load_partition(Path("data/processed/m3-verified"), "ieee_cis")
    train, validation, test = chronological_masks(times)
    categories = sorted(frame.loc[train, "transaction_category"].dropna().unique())
    features = pd.DataFrame({"amount": frame.amount})
    for category in categories:
        features["product_" + category] = frame.transaction_category.eq(category).astype(int)
    model = XGBClassifier(n_estimators=100, max_depth=4, learning_rate=.08, tree_method="hist",
                          random_state=42, n_jobs=2)
    model.fit(features[train], labels[train])
    val = model.predict_proba(features[validation])[:, 1]
    cutoff = choose_threshold(labels[validation], val)
    results = evaluate(labels[test], model.predict_proba(features[test])[:, 1], cutoff)
    model.save_model(out / "ieee_xgb.json")
    sample = DMatrix(features[test].iloc[:10])
    booster = model.get_booster()
    effects = booster.predict(sample, pred_contribs=True)
    np.testing.assert_allclose(effects.sum(axis=1), booster.predict(sample, output_margin=True), atol=1e-5)
    pd.DataFrame(effects, columns=[*features.columns, "baseline_log_odds"]).to_csv(out / "tree_shap.csv", index=False)
    return results


def encode(windows, weights, kind):
    # Two hidden units. Both directions see only the 14 days preceding the forecast.
    directions = [windows] if kind == "LSTM" else [windows, windows[:, ::-1]]
    width = 8 if kind == "LSTM" else 2
    matrices = weights.reshape(len(directions), 4, width)
    states = []
    for sequence, matrix in zip(directions, matrices):
        hidden = np.zeros((len(sequence), 2))
        cell = np.zeros_like(hidden)
        for day in sequence.T:
            activation = np.column_stack((day, hidden, np.ones(len(day)))) @ matrix
            if kind == "LSTM":
                write, forget, output, candidate = np.split(activation, 4, axis=1)
                cell = expit(forget) * cell + expit(write) * np.tanh(candidate)
                hidden = expit(output) * np.tanh(cell)
            else:
                hidden = np.tanh(activation)
        states.append(hidden)
    return np.column_stack([*states, np.ones(len(windows))])


def benchmark_forecast(out):
    data = pd.read_csv("models/runs/m6-retail/daily_history.csv")
    values = data.invoice_line_count.to_numpy(dtype=float)
    split = data.index[data.date.eq("2011-08-19")][0]
    center, scale = values[:split].mean(), values[:split].std()
    normalized = (values - center) / scale
    samples = np.lib.stride_tricks.sliding_window_view(normalized[:split], 21)
    windows, targets = samples[:, :14], samples[:, 14:]
    origins = np.arange(split, len(values)-6, 7)
    history = np.array([normalized[t-14:t] for t in origins])
    actual = np.array([values[t:t+7] for t in origins])
    report = {}
    predictions = pd.DataFrame({"date":data.date.iloc[split:].values, "actual":actual.ravel()})
    for kind, size in [("LSTM",32), ("BiRNN",16)]:
        def fit_head(weights):
            design = encode(windows, weights, kind)
            head = np.linalg.solve(design.T @ design + .1*np.eye(design.shape[1]), design.T @ targets)
            loss = (np.square(design @ head - targets).sum() + .1*np.square(head).sum()) / targets.size
            return loss, head
        fit = minimize(lambda w: fit_head(w)[0], np.random.RandomState(42).normal(0,.3,size),
                       method="L-BFGS-B", options={"maxiter":18})
        head = fit_head(fit.x)[1]
        estimate = np.maximum(0, (encode(history, fit.x, kind) @ head)*scale + center)
        predictions[kind] = estimate.ravel()
        report[kind] = {"fit_iterations":int(fit.nit), "optimizer_message":str(fit.message),
                        "validation_wape":float(abs(estimate[:8]-actual[:8]).sum()/actual[:8].sum()),
                        "holdout_wape":float(abs(estimate[8:]-actual[8:]).sum()/actual[8:].sum())}
        np.savez(out / (kind + ".npz"), weights=fit.x, head=head, center=center, scale=scale)
    predictions.to_csv(out / "invoice_forecast_backtest.csv", index=False)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    out.mkdir(exist_ok=False)
    report = {"IEEE_XGBoost":benchmark_fraud(out), "invoice_line_count":benchmark_forecast(out)}
    (out / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
