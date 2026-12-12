"""Historical case selection and the local analyst decision journal."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


SOURCES = {
    "credit_card": "Credit Card", "ieee_cis": "IEEE-CIS",
    "paysim": "PaySim", "online_retail_ii": "Online Retail II",
}
NEXT_STEPS = {
    "credit_card": "Review the anonymized feature evidence alongside any available transaction context.",
    "ieee_cis": "Check the amount and product category against comparable purchases.",
    "paysim": "Check the transfer category and amount against comparable mobile-money activity.",
    "online_retail_ii": "Compare invoice activity with nearby trading days and inspect the underlying invoices.",
}
INITIAL_REVIEW = {"status": "open", "note": "", "version": 0, "updated_at": None}


class ReviewConflict(Exception):
    """Another decision was recorded after the analyst loaded the case."""


def flagged_examples(explanations):
    """Use only saved M7 examples that satisfied the originating model's alert rule."""
    result = {}
    for task, groups in (("anomaly", explanations["anomaly_sensitivity"]), ("fraud", explanations["fraud"])):
        for source, examples in groups.items():
            serial = 0
            for example in examples:
                threshold = example["alert_threshold"]
                if task == "fraud":
                    score = example["model_score"]
                    if score < threshold:
                        continue
                    contributions = example["feature_contributions"]
                    name = max(contributions, key=lambda key: abs(contributions[key]))
                    scale = "log odds" if example["scale"] == "log_odds" else "model score"
                    reason = (f"{name} made the largest individual contribution in absolute terms "
                              f"({contributions[name]:+.4f} on the {scale} scale).")
                else:
                    score = example["score"]
                    if score <= threshold:
                        continue
                    effect = max(example["sensitivity"], key=lambda row: abs(row["original_minus_replacement_score"]))
                    reason = (f"Replacing {effect['feature']} with its training median changed the anomaly "
                              f"score from {score:.4f} to {effect['score_with_feature_at_fit_median']:.4f}.")
                    if source == "online_retail_ii":
                        feature = effect["feature"]
                        observed = example["observed_features"][feature]
                        typical = example["fit_feature_medians"][feature]
                        reason = (f"The day's {feature.replace('_', ' ')} was {observed:,.2f}, compared with "
                                  f"a training-day median of {typical:,.2f}. Holding the other measurements fixed, "
                                  f"using that median moves the score from {score:.4f} to "
                                  f"{effect['score_with_feature_at_fit_median']:.4f}. The alert cutoff is {threshold:.4f}.")
                # Preserve analyst links across restarts, without assigning old decisions to changed examples.
                fingerprint = hashlib.sha256(json.dumps(example, sort_keys=True).encode("utf-8")).hexdigest()[:16]
                case_id = f"{source}-{task}-{fingerprint}"
                serial += 1
                unit = "retail_day" if source == "online_retail_ii" else "transaction"
                result[case_id] = {
                    "id": case_id, "title": f"{SOURCES[source]} {task} alert {serial}", "source": source,
                    "task": task, "unit": unit, "event_date": example.get("local_date"), "score": score,
                    "threshold": threshold, "decision_rule": "score >= threshold" if task == "fraud" else "score > threshold",
                    "reason": reason, "next_step": NEXT_STEPS[source],
                }
    return result


class ReviewJournal:
    """One immutable event per accepted decision, with optimistic concurrency per case."""

    def __init__(self, directory):
        self.path = Path(directory) / "reviews.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS reviews (
                case_id TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL,
                note TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (case_id, version)
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS intake (id TEXT PRIMARY KEY, fingerprint TEXT, payload TEXT)")

    def imported(self):
        with closing(sqlite3.connect(str(self.path))) as db:
            return {key: json.loads(payload) for key, payload in db.execute("SELECT id,payload FROM intake")}

    def save_import(self, rows):
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for key, fingerprint, result in rows:
                previous = db.execute("SELECT fingerprint FROM intake WHERE id=?", (key,)).fetchone()
                if previous and previous[0] != fingerprint:
                    raise ReviewConflict("A record ID already exists with different inputs. Check the identifier.")
                db.execute("INSERT OR IGNORE INTO intake VALUES (?,?,?)", (key, fingerprint, json.dumps(result)))

    def latest(self):
        with closing(sqlite3.connect(str(self.path))) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT r.case_id, r.version, r.status, r.note, r.updated_at FROM reviews AS r
                JOIN (SELECT case_id, MAX(version) AS version FROM reviews GROUP BY case_id) AS latest
                USING (case_id, version)
            """)
            return {row["case_id"]: {key: row[key] for key in INITIAL_REVIEW} for row in rows}

    def history(self, case_id):
        with closing(sqlite3.connect(str(self.path))) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT status, note, version, updated_at FROM reviews WHERE case_id = ? ORDER BY version",
                (case_id,),
            )]

    def record(self, case_id, expected_version, status, note):
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version, = db.execute(
                "SELECT COALESCE(MAX(version), 0) FROM reviews WHERE case_id = ?", (case_id,),
            ).fetchone()
            if version != expected_version:
                raise ReviewConflict("This case has changed. Reload it before saving another decision.")
            now = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, ?)", (case_id, version + 1, status, note, now))
            return {"version": version + 1, "status": status, "note": note, "updated_at": now}
