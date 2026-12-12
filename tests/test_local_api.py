import http.client
import json
import threading
import unittest
from tempfile import TemporaryDirectory
from http.server import ThreadingHTTPServer
from unittest.mock import Mock

from src.local_api import MAX_BODY, ROOT, RequestError, create_server, handler_for, numeric, validate_fields


class APITests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.get.return_value = {"status": "ok"}
        self.api.post.return_value = {"flagged": True}
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.api))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def request(self, method, path, body=None, content_type="application/json", **extra_headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body, headers={"Content-Type": content_type, **extra_headers})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_health_and_prediction_use_json(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"status": "ok"}))
        self.assertEqual(self.request("POST", "/v1/fraud/paysim", '{"amount": 3}'), (200, {"flagged": True}))
        self.api.post.assert_called_once_with("/v1/fraud/paysim", {"amount": 3})

    def test_bad_requests_stop_before_model_invocation(self):
        for body, content_type, status in [
            ("{", "application/json", 400),
            ('{"x": 1, "x": 2}', "application/json", 400),
            ("{}", "text/plain", 415),
            (" " * (MAX_BODY + 1), "application/json", 413),
        ]:
            with self.subTest(status=status):
                self.assertEqual(self.request("POST", "/v1/fraud/paysim", body, content_type)[0], status)
        self.api.post.assert_not_called()

    def test_catalog_errors_use_json_status(self):
        self.api.get.side_effect = RequestError(404, "Unknown endpoint")
        self.assertEqual(self.request("GET", "/missing"), (404, {"error": "Unknown endpoint"}))

    def test_allows_local_clients_and_rejects_foreign_hosts_or_origins(self):
        self.assertEqual(self.request("GET", "/health", Host="localhost:8000")[0], 200)
        self.assertEqual(self.request("GET", "/health", Host="outside.invalid")[0], 403)
        self.assertEqual(self.request("POST", "/v1/operations/cases/x/review", "{}", Origin="http://outside.invalid")[0], 403)
        self.api.post.assert_not_called()


class InputValidationTests(unittest.TestCase):
    def test_requires_expected_fields(self):
        with self.assertRaisesRegex(RequestError, "Missing"):
            validate_fields({"TransactionID": 1}, ["amount"])

    def test_rejects_non_finite_and_non_numeric_inputs(self):
        for amount in (float("nan"), float("inf"), True, "3", -1, 10 ** 400, 1e100):
            with self.subTest(amount=amount), self.assertRaises(RequestError):
                numeric({"amount": amount}, "amount", nonnegative=True)


class SavedArtifactHTTPTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / "models/runs/m7/explanations.json").is_file(), "requires local milestone artifacts")
    def test_all_five_models_and_analytics_over_http(self):
        with TemporaryDirectory() as state, create_server(port=0, state_dir=state) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def request(path, values=None, expected=200, *, mime="application/json"):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                try:
                    connection.request("GET" if values is None else "POST", path,
                                       None if values is None else json.dumps(values),
                                       {"Content-Type": "application/json"})
                    response = connection.getresponse()
                    self.assertEqual(response.status, expected)
                    self.assertEqual(response.headers.get_content_type(), mime)
                    content = response.read()
                    return json.loads(content) if mime == "application/json" else content.decode("utf-8")
                finally:
                    connection.close()

            try:
                self.assertEqual(request("/health")["models_loaded"], 5)
                cases = request("/v1/operations/cases")["cases"]
                self.assertEqual(len(cases), 8)
                intake = "/v1/intake/anomaly/online_retail_ii"
                sample = "record_id,line_count,positive_line_value,median_absolute_line_value\nday,1633,200938.6,9.48"
                self.assertTrue(request(intake, {"csv": sample})["results"][0]["flagged"])
                request(intake, {"csv": sample})
                request(intake, {"csv": sample.replace("1633", "1634")}, expected=409)
                request(intake, {"csv": sample.replace("day,", "other,") + "\nbad,wrong,1,2"}, expected=422)
                self.assertEqual(len(request("/v1/operations/cases")["cases"]), 9)
                self.assertEqual(len({case["source"] for case in cases}), 4)
                for case in cases:
                    exceeds = case["score"] >= case["threshold"] if case["task"] == "fraud" else case["score"] > case["threshold"]
                    self.assertTrue(exceeds)
                    self.assertTrue(case["reason"])
                    self.assertEqual(case["review"]["version"], 0)
                path = f"/v1/operations/cases/{cases[0]['id']}"
                review = {"version": 0, "status": "investigating", "note": "Review this historical case"}
                self.assertEqual(request(f"{path}/review", review)["review"]["version"], 1)
                request(f"{path}/review", review, expected=409)
                for invalid in ({"version": True}, {"status": "blocked"}, {"note": "x" * 1001}, {"extra": 1},
                                {"note": "\ud800"}):
                    request(f"{path}/review", {**review, **invalid}, expected=422)
                request("/v1/operations/cases/absent/review", review, expected=404)
                self.assertEqual(request(f"{path}/history")["history"][0]["note"], review["note"])
                updated = {row["id"]: row for row in request("/v1/operations/cases")["cases"]}
                self.assertEqual(updated[cases[0]["id"]]["review"]["status"], "investigating")
                card = {f"V{i}": 0.0 for i in range(1, 29)}
                card_fraud = request("/v1/fraud/credit_card", {**card, "Time": 60, "Amount": 100})
                self.assertEqual(card_fraud["threshold"], request("/v1/reports/fraud-credit_card")["test"]["threshold"])
                self.assertEqual(request("/v1/fraud/ieee_cis", {"amount": 100, "transaction_category": "W"})["model"],
                                 "logistic_regression")
                self.assertEqual(request("/v1/fraud/paysim", {"amount": 100, "transaction_category": "TRANSFER"})["model"],
                                 "decision_tree")
                self.assertEqual(request("/v1/anomaly/credit_card", {**card, "amount": 100})["model"], "isolation_forest")
                explanations = request("/v1/explanations")
                retail_case = explanations["anomaly_sensitivity"]["online_retail_ii"][0]
                observed = retail_case["observed_features"]
                retail = request("/v1/anomaly/online_retail_ii", {**observed, "line_count": int(observed["line_count"])})
                self.assertAlmostEqual(retail["score"], retail_case["score"], places=12)
                self.assertTrue(retail["flagged"])
                forecast = request("/v1/forecast")
                self.assertEqual(forecast["kind"], "historical_example")
                self.assertEqual(len(forecast["predictions"]), 14)
                if (ROOT / "dashboard/index.html").is_file():
                    self.assertIn("forecast-chart", request("/dashboard", mime="text/html"))
                    self.assertIn("getContext", request("/dashboard/app.js", mime="text/javascript"))
                    self.assertIn(".primary-grid", request("/dashboard/styles.css", mime="text/css"))
                holdout = request("/v1/forecast/backtest")
                self.assertEqual(holdout["kind"], "historical_holdout")
                self.assertEqual(len(holdout["predictions"]), 112)
                self.assertEqual(len({(row["date"], row["target"]) for row in holdout["predictions"]}), 112)
                request("/v1/fraud/paysim", {"amount": 100, "transaction_category": "unknown"}, expected=422)
            finally:
                server.shutdown()
                worker.join()
