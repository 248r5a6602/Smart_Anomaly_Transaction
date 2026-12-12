"""Score an IEEE transaction CSV in bounded batches using the fitted local model."""
import argparse
import csv
import json
import os
import pickle
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd


def score_file(source, destination):
    run = Path(__file__).resolve().parents[1] / "models/runs/m4-ieee"
    with (run / "model.pkl").open("rb") as stream:
        model = pickle.load(stream)
    threshold = json.loads((run / "report.json").read_text())["test"]["threshold"]
    allowed = model.steps[0][1].named_transformers_["category"].categories_[0]
    count = flags = 0
    if destination.exists():
        raise FileExistsError(destination)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        with staged.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow(["TransactionID", "score", "threshold", "flagged"])
            for frame in pd.read_csv(source, usecols=["TransactionID", "TransactionAmt", "ProductCD"],
                                     dtype={"TransactionID": str}, chunksize=25000):
                values = frame.rename(columns={"TransactionAmt": "amount", "ProductCD": "transaction_category"})
                if (values.TransactionID.isna().any() or not values.transaction_category.isin(allowed).all()
                        or not np.isfinite(values.amount).all() or (values.amount < 0).any()):
                    raise ValueError("Missing identifier, invalid amount or unknown IEEE product category")
                scores = model.predict_proba(values[["amount", "transaction_category"]])[:, 1]
                flagged = scores >= threshold
                writer.writerows(zip(values.TransactionID, scores, [threshold] * len(scores), flagged))
                count += len(scores)
                flags += int(flagged.sum())
        if os.name == "nt":
            staged.rename(destination)  # Windows refuses an existing destination.
        else:
            os.link(staged, destination)
    finally:
        if staged.exists():
            staged.unlink()
    print(f"{count} rows scored, {flags} flagged, cutoff {threshold:.8f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    score_file(args.source, args.destination)
