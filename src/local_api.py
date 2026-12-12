"""Serve the verified milestone artifacts and local analyst review dashboard."""

import argparse
import csv
import hashlib
import io
from datetime import datetime, timezone
import json
import logging
import math
from itertools import permutations
import os
import pickle
import re
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

from src.operations import INITIAL_REVIEW, NEXT_STEPS, ReviewConflict, ReviewJournal, flagged_examples

ROOT = Path(__file__).resolve().parents[1]
CARD_FEATURES = ["amount", *(f"V{i}" for i in range(1, 29))]
RETAIL_FEATURES = ["line_count", "positive_line_value", "median_absolute_line_value"]


def retail_shap(model, observed, reference):
    """Exact Shapley decomposition of the anomaly score against one training-median day."""
    inputs = [{name: observed[name] if mask & (1 << i) else reference[name]
               for i, name in enumerate(RETAIL_FEATURES)} for mask in range(8)]
    scores = -model.score_samples(pd.DataFrame(inputs))
    effects = dict.fromkeys(RETAIL_FEATURES, 0.0)
    for order in permutations(range(3)):
        mask = 0
        for i in order:
            updated = mask | (1 << i)
            effects[RETAIL_FEATURES[i]] += (scores[updated] - scores[mask]) / 6
            mask = updated
    if not math.isclose(scores[0] + sum(effects.values()), scores[7], abs_tol=1e-10):
        raise ValueError("Retail attribution failed score reconciliation")
    return (f" Compared with the training-median day (score {scores[0]:.4f}), "
            + ", ".join(f"{k.replace('_', ' ')} contributed {v:+.4f}" for k, v in effects.items())
            + f" to the final score of {scores[7]:.4f}.")
FRAUD_RUNS = {"credit_card": "m1-first", "ieee_cis": "m4-ieee", "paysim": "m4-paysim"}
ANOMALY_RUNS = {"credit_card": "m5-credit-card-verified", "online_retail_ii": "m5-retail-verified"}
REPORT_RUNS = {
    **{f"fraud-{source}": run for source, run in FRAUD_RUNS.items()},
    **{f"anomaly-{source}": run for source, run in ANOMALY_RUNS.items()},
    "retail-forecast": "m6-retail",
}
MAX_BODY = 16384
DASHBOARD_ASSETS = {
    "/dashboard": ("index.html", "text/html; charset=utf-8"),
    "/dashboard/": ("index.html", "text/html; charset=utf-8"),
    "/dashboard/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/dashboard/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def parse_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise RequestError(400, f"Duplicate JSON key: {key}")
        value[key] = item
    return value


def validate_fields(body, expected):
    if not isinstance(body, dict):
        raise RequestError(422, "Request must be a JSON object")
    missing, extra = sorted(set(expected) - body.keys()), sorted(body.keys() - set(expected))
    if missing or extra:
        raise RequestError(422, f"Invalid fields. Missing: {missing}. Unexpected: {extra}.")


def numeric(body, name, *, nonnegative=False):
    value = body[name]
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and abs(value) <= 3.4028235e38
    except OverflowError:
        valid = False
    if not valid or (nonnegative and value < 0):
        rule = "finite nonnegative number" if nonnegative else "finite number"
        raise RequestError(422, f"{name} must be a {rule} within the model's numeric range")
    return float(value)


class IntelligenceAPI:
    def __init__(self, root, state_dir=None):
        runs = root / "models" / "runs"
        self.reports = {name: read_json(runs / run / "report.json") for name, run in REPORT_RUNS.items()}
        self.models = {}
        for source, run in {**{f"fraud-{k}": v for k, v in FRAUD_RUNS.items()},
                            **{f"anomaly-{k}": v for k, v in ANOMALY_RUNS.items()}}.items():
            # Paths are fixed local artifacts. Requests cannot supply model paths.
            with (runs / run / "model.pkl").open("rb") as stream:
                self.models[source] = pickle.load(stream)
        self.explanations = read_json(runs / "m7" / "explanations.json")
        self.cases = flagged_examples(self.explanations)
        retail_model = self.models["anomaly-online_retail_ii"]
        for example in self.explanations["anomaly_sensitivity"]["online_retail_ii"]:
            for case in self.cases.values():
                if case["source"] == "online_retail_ii" and case["event_date"] == example["local_date"]:
                    case["reason"] += retail_shap(retail_model, example["observed_features"], example["fit_feature_medians"])
        self.journal = ReviewJournal(state_dir or os.environ.get("SMART_ANOMALY_STATE_DIR") or root / "var")
        with (runs / "m6-retail" / "seven_day_forecast.csv").open(encoding="utf-8", newline="") as stream:
            self.forecasts = [
                {**row, "horizon": int(row["horizon"]), "forecast": float(row["forecast"])}
                for row in csv.DictReader(stream)
            ]
        with (runs / "m6-retail" / "holdout_predictions.csv").open(encoding="utf-8", newline="") as stream:
            self.forecast_backtest = [
                {**row, "horizon": int(row["horizon"]), "forecast": float(row["forecast"]), "actual": float(row["actual"])}
                for row in csv.DictReader(stream)
            ]

    def get(self, path):
        if path == "/health":
            return {"status": "ok", "api_version": "v1", "models_loaded": len(self.models)}
        if path == "/":
            return {"health": "/health", "report_names": list(self.reports),
                    "report_route": "/v1/reports/{report_name}", "forecast": "/v1/forecast",
                    "explanations": "/v1/explanations", "fraud_sources": list(FRAUD_RUNS),
                    "anomaly_sources": list(ANOMALY_RUNS), "fraud_route": "/v1/fraud/{source}",
                    "anomaly_route": "/v1/anomaly/{source}", "operations_cases": "/v1/operations/cases",
                    "review_route": "/v1/operations/cases/{id}/review", "history_route": "/v1/operations/cases/{id}/history"}
        if path == "/v1/operations/cases":
            reviews = self.journal.latest()
            cases = {**self.journal.imported(), **self.cases}
            return {"kind": "review_queue", "cases": [
                {**case, "review": reviews.get(case_id, INITIAL_REVIEW)} for case_id, case in cases.items()
                if case.get("flagged", True)
            ]}
        segments = path.split("/")
        if len(segments) == 6 and segments[1:4] == ["v1", "operations", "cases"] and segments[5] == "history":
            if segments[4] not in self.cases and not self.journal.imported().get(segments[4], {}).get("flagged"):
                raise RequestError(404, "Unknown case")
            return {"history": self.journal.history(segments[4])}
        if path == "/v1/forecast":
            return {"source": "online_retail_ii", "kind": "historical_example", "predictions": self.forecasts}
        if path == "/v1/forecast/backtest":
            return {"source": "online_retail_ii", "kind": "historical_holdout", "predictions": self.forecast_backtest}
        if path == "/v1/explanations":
            return self.explanations
        prefix = "/v1/reports/"
        if path.startswith(prefix) and path[len(prefix):] in self.reports:
            return self.reports[path[len(prefix):]]
        raise RequestError(404, "Unknown endpoint or report")

    def post(self, path, body):
        parts = path.split("/")
        if len(parts) == 5 and parts[1:3] == ["v1", "intake"]:
            return self.intake(parts[3], parts[4], body)
        if len(parts) == 6 and parts[1:4] == ["v1", "operations", "cases"] and parts[5] == "review":
            case = self.cases.get(parts[4]) or self.journal.imported().get(parts[4])
            if case is None or not case.get("flagged", True):
                raise RequestError(404, "Unknown case")
            validate_fields(body, ["status", "note", "version"])
            if body["status"] not in ("open", "investigating", "closed"):
                raise RequestError(422, "Unknown review status")
            if not isinstance(body["note"], str) or len(body["note"]) > 1000:
                raise RequestError(422, "Review note must be text up to 1000 characters")
            try:
                body["note"].encode("utf-8")
            except UnicodeEncodeError as error:
                raise RequestError(422, "Review note contains invalid text") from error
            if type(body["version"]) is not int or body["version"] < 0:
                raise RequestError(422, "Review version must be a nonnegative integer")
            try:
                review = self.journal.record(case["id"], body["version"], body["status"], body["note"])
            except ReviewConflict as error:
                raise RequestError(409, str(error)) from error
            return {**case, "review": review}
        if len(parts) != 4 or parts[1] != "v1":
            raise RequestError(404, "Unknown prediction endpoint")
        task, source = parts[2:]
        key = f"{task}-{source}"
        if key not in self.models:
            raise RequestError(404, "Unknown prediction endpoint")
        model = self.models[key]
        report = self.reports[key]
        if task == "fraud":
            values = self.fraud_input(source, model, body)
            score = float(model.predict_proba(pd.DataFrame([values]))[0, 1])
            threshold = report["test"]["threshold"]
            flagged = score >= threshold
            selected_model = report["selected_model"]
        else:
            values = self.anomaly_input(source, body)
            score = float(-model.score_samples(pd.DataFrame([values]))[0])
            threshold = report["threshold"]
            flagged = score > threshold
            selected_model = report["detector"]
        return {"source": source, "task": task, "model": selected_model, "score": score,
                "threshold": threshold, "flagged": flagged,
                "decision_rule": "score >= threshold" if task == "fraud" else "score > threshold"}

    def intake(self, task, source, body):
        validate_fields(body, ["csv"])
        if f"{task}-{source}" not in self.models:
            raise RequestError(404, "Unknown intake model")
        if not isinstance(body["csv"], str):
            raise RequestError(422, "Provide CSV text")
        reader = csv.DictReader(io.StringIO(body["csv"].lstrip("\ufeff")), strict=True)
        rows = []
        results = []
        try:
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                raise ValueError("Duplicate column names")
            for index, row in enumerate(reader, 1):
                if index > 100 or None in row or None in row.values():
                    raise ValueError("Use up to 100 complete rows per upload")
                record = (row.get("record_id") or row.get("TransactionID") or "").strip()
                if not record or len(record) > 100:
                    raise ValueError("Provide record_id or TransactionID (1–100 characters)")
                if source in ("ieee_cis", "paysim"):
                    amount = "TransactionAmt" if source == "ieee_cis" else "amount"
                    category = "ProductCD" if source == "ieee_cis" else "type"
                    values = {"amount": float(row["amount"] if "amount" in row else row[amount]),
                              "transaction_category": row.get("transaction_category") or row[category]}
                else:
                    fields = RETAIL_FEATURES if source == "online_retail_ii" else (
                        CARD_FEATURES if task == "anomaly" else self.models["fraud-credit_card"].feature_names_in_)
                    values = {name: (int(row[name]) if name == "line_count" else
                              float(row["Amount"] if name == "amount" and "amount" not in row else row[name]))
                              for name in fields}
                result = self.post(f"/v1/{task}/{source}", values)
                key = hashlib.sha256(json.dumps([source, task, record]).encode()).hexdigest()
                digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
                reason = (f"The {result['model']} model scored this record {result['score']:.4f} "
                          f"with an alert cutoff of {result['threshold']:.4f}. ")
                if source in ("ieee_cis", "paysim"):
                    reason += f"Evaluated amount {values['amount']:,.2f} and category {values['transaction_category']}."
                elif source == "online_retail_ii":
                    typical = self.reports["anomaly-online_retail_ii"]["retail_context"]["fit_feature_medians"]
                    reason += "Observed / training median: " + ", ".join(
                        f"{name.replace('_', ' ')} {values[name]:,.2f} / {typical[name]:,.2f}" for name in fields)
                    if result["flagged"]:
                        reason += retail_shap(self.models["anomaly-online_retail_ii"], values, typical)
                else:
                    reason += "Inputs include the source's anonymized V1–V28 features."
                case = dict(result, id=key, title=f"Submitted · {record}", reason=reason,
                            unit="retail_day" if source == "online_retail_ii" else "transaction",
                            event_date=None, submitted_at=datetime.now(timezone.utc).isoformat(),
                            next_step=NEXT_STEPS[source])
                rows.append((key, digest, case))
                results.append(dict(result, record_id=record))
            if not rows:
                raise ValueError("Provide a header and at least one data row")
            self.journal.save_import(rows)
        except ReviewConflict as error:
            raise RequestError(409, str(error)) from error
        except (ValueError, KeyError, csv.Error) as error:
            raise RequestError(422, f"CSV near line {reader.line_num}: {error}") from error
        return {"results": results}

    @staticmethod
    def fraud_input(source, model, body):
        if source == "credit_card":
            expected = model.feature_names_in_.tolist()
            validate_fields(body, expected)
            return {name: numeric(body, name, nonnegative=name in ("Time", "Amount")) for name in expected}
        validate_fields(body, ["amount", "transaction_category"])
        category = body["transaction_category"]
        encoder = model.steps[0][1].named_transformers_["category"]
        available = sorted(value for value in encoder.categories_[0] if isinstance(value, str))
        if not isinstance(category, str) or category not in available:
            raise RequestError(422, f"transaction_category must be one of {available}")
        return {"amount": numeric(body, "amount", nonnegative=True), "transaction_category": category}

    @staticmethod
    def anomaly_input(source, body):
        expected = CARD_FEATURES if source == "credit_card" else RETAIL_FEATURES
        validate_fields(body, expected)
        if source == "online_retail_ii" and (type(body["line_count"]) is not int or body["line_count"] < 1):
            raise RequestError(422, "line_count must be a positive integer")
        return {name: numeric(body, name, nonnegative=source == "online_retail_ii" or name == "amount")
                for name in expected}


def handler_for(api, assets=None):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def send_json(self, status, body):
            data = json.dumps(body, allow_nan=False).encode("utf-8")
            self.send_bytes(status, data, "application/json; charset=utf-8")

        def send_bytes(self, status, data, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def read_body(self):
            if self.headers.get_content_type() != "application/json":
                raise RequestError(415, "Use application/json")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                raise RequestError(400, "A valid Content-Length is required")
            length = int(lengths[0])
            limit = 1048576 if urlsplit(self.path).path.startswith("/v1/intake/") else MAX_BODY
            if not 0 < length <= limit:
                raise RequestError(413, "Request body size is outside the allowed range")
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"), object_pairs_hook=parse_pairs)
            except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
                raise RequestError(400, "Invalid JSON body") from error
            except TimeoutError as error:
                raise RequestError(408, "Request timed out") from error

        def dispatch(self, method):
            try:
                path = urlsplit(self.path).path
                hosts = self.headers.get_all("Host", [])
                if len(hosts) != 1 or not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", hosts[0], re.I):
                    raise RequestError(403, "Use a localhost address to access the application")
                if method == "POST" and "Origin" in self.headers:
                    if self.headers.get_all("Origin") != [f"http://{hosts[0]}"]:
                        raise RequestError(403, "Cross-origin requests are disabled")
                if method == "GET" and assets is not None and path in DASHBOARD_ASSETS:
                    filename, content_type = DASHBOARD_ASSETS[path]
                    self.send_bytes(200, (assets / filename).read_bytes(), content_type)
                    return
                body = api.get(path) if method == "GET" else api.post(path, self.read_body())
            except RequestError as error:
                self.send_json(error.status, {"error": str(error)})
                if error.status == 413:
                    # Give the client the rejection before closing with unread input (Windows can reset it).
                    self.connection.shutdown(socket.SHUT_WR)
                    deadline = time.monotonic() + 0.2
                    remaining = MAX_BODY * 4
                    while remaining and time.monotonic() < deadline:
                        self.connection.settimeout(max(0.001, deadline - time.monotonic()))
                        try:
                            data = self.rfile.read1(remaining)
                        except OSError:
                            break
                        if not data:
                            break
                        remaining -= len(data)
            except Exception:
                logging.exception("Local API request failed")
                self.send_json(500, {"error": "Prediction or artifact loading failed"})
            else:
                self.send_json(200, body)

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

    return Handler


def create_server(root=ROOT, port=8000, state_dir=None, host="127.0.0.1"):
    return ThreadingHTTPServer((host, port), handler_for(IntelligenceAPI(root, state_dir), root / "dashboard"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--state-dir", type=Path, help="Writable directory for the local review database")
    parser.add_argument("--host", choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1",
                        help="Use 0.0.0.0 only inside a container whose host port is published on loopback")
    args = parser.parse_args()
    with create_server(port=args.port, state_dir=args.state_dir, host=args.host) as server:
        print(f"API ready at http://127.0.0.1:{server.server_port}", flush=True)
        print(f"Dashboard: http://127.0.0.1:{server.server_port}/dashboard", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
