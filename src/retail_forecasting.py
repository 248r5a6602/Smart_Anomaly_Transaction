"""Forecast recorded Online Retail II activity in seven-day calendar windows."""

import argparse
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd

from src.anomaly_benchmarks import read_canonical
from src.ingest_transactions import digest

HORIZON = 7
WEEKS_PER_SPLIT = 8
TARGETS = ["invoice_line_count", "net_line_value"]
METHODS = ("same_day_last_week", "weekday_mean_4_weeks", "trailing_7_day_mean")


def calendar_totals(lines):
    """Build calendar-day totals for recorded lines, trimming the two boundary dates."""
    if lines.empty or lines[["event_time_local", "amount"]].isna().any().any():
        raise ValueError("Forecasting requires dated lines with known amounts")
    daily = lines.assign(date=lines["event_time_local"].dt.normalize()).groupby("date").agg(
        invoice_line_count=("amount", "size"), net_line_value=("amount", "sum"))
    dates = pd.date_range(daily.index.min(), daily.index.max(), freq="D", name="date")
    daily = daily.reindex(dates)
    daily["observed_lines"] = daily["invoice_line_count"].notna()
    daily["invoice_line_count"] = daily["invoice_line_count"].fillna(0).astype("int64")
    daily["net_line_value"] = daily["net_line_value"].fillna(0).astype("float64")
    return daily.iloc[1:-1]


def predict_week(history, method):
    if len(history) < 4 * HORIZON:
        raise ValueError("Need at least four weeks of history")
    if method == "same_day_last_week":
        return history[-HORIZON:].copy()
    if method == "weekday_mean_4_weeks":
        return history[-4 * HORIZON:].reshape(4, HORIZON).mean(axis=0)
    if method == "trailing_7_day_mean":
        return np.full(HORIZON, history[-HORIZON:].mean())
    raise ValueError(f"Unknown forecast method: {method}")


def forecast_errors(actual, forecast):
    error = np.asarray(forecast) - np.asarray(actual)
    absolute_error = np.abs(error)
    denominator = np.abs(actual).sum()
    return {"mae": float(absolute_error.mean()), "rmse": float(np.sqrt(np.square(error).mean())),
            "wape": float(absolute_error.sum() / denominator) if denominator else None,
            "mean_error": float(error.mean())}


def backtest(series, origins, method):
    """Predict each week using only observations strictly before its first date."""
    results = []
    history = series.to_numpy(dtype=float)
    for start in origins:
        predictions = predict_week(history[:start], method)
        dates = series.index[start:start + HORIZON]
        if len(dates) != HORIZON:
            raise ValueError("Backtest window has missing dates")
        for horizon, date in enumerate(dates, 1):
            index = start + horizon - 1
            results.append({"origin": series.index[start - 1], "date": date, "horizon": horizon,
                            "actual": history[index], "forecast": predictions[horizon - 1]})
    return pd.DataFrame(results)


def run(input_path, output):
    lines = read_canonical(input_path, ["event_time_local", "amount"])
    daily = calendar_totals(lines)
    first_origin = len(daily) - 2 * WEEKS_PER_SPLIT * HORIZON
    if first_origin < 4 * HORIZON:
        raise ValueError("Insufficient daily history for validation and holdout")
    validation = range(first_origin, first_origin + WEEKS_PER_SPLIT * HORIZON, HORIZON)
    holdout = range(validation.stop, len(daily), HORIZON)
    report = {
        "source": "online_retail_ii", "input_sha256": digest(input_path), "input_line_count": len(lines),
        "calendar": {"observed_first": str(lines["event_time_local"].min().date()),
                     "observed_last": str(lines["event_time_local"].max().date()),
                     "model_first": str(daily.index.min().date()), "model_last": str(daily.index.max().date()),
                     "model_days": len(daily), "zero_observation_days": int((~daily["observed_lines"]).sum())},
        "horizon_days": HORIZON, "weekly_origins_per_split": WEEKS_PER_SPLIT,
        "selection_metric": "minimum validation MAE",
        "versions": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        "targets": {},
    }
    final_rows = []
    next_rows = []
    for target in TARGETS:
        series = daily[target]
        candidates = {}
        for method in METHODS:
            rows = backtest(series, validation, method)
            candidates[method] = forecast_errors(rows["actual"], rows["forecast"])
        selected = min(METHODS, key=lambda method: candidates[method]["mae"])
        tests = backtest(series, holdout, selected)
        tests.insert(0, "target", target)
        final_rows.append(tests)
        report["targets"][target] = {
            "validation_first": str(series.index[validation.start].date()),
            "validation_last": str(series.index[validation.stop - 1].date()),
            "validation": candidates, "selected_method": selected,
            "holdout_first": str(tests["date"].min().date()),
            "holdout_last": str(tests["date"].max().date()),
            "holdout": forecast_errors(tests["actual"], tests["forecast"]),
        }
        following = predict_week(series.to_numpy(dtype=float), selected)
        for day, forecast in enumerate(following, 1):
            next_rows.append({"target": target, "as_of": series.index[-1], "horizon": day,
                              "date": series.index[-1] + pd.Timedelta(days=day), "forecast": forecast})
    output.mkdir(parents=True, exist_ok=False)
    daily.to_csv(output / "daily_history.csv")
    pd.concat(final_rows, ignore_index=True).to_csv(output / "holdout_predictions.csv", index=False)
    pd.DataFrame(next_rows).to_csv(output / "seven_day_forecast.csv", index=False)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/processed/m3-verified/online_retail_ii_raw.parquet"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    run(args.input, args.output)
