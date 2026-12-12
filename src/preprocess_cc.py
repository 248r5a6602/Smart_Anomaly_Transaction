"""Reproducible preprocessing for the Credit Card Fraud dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Tuple

import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
LABEL = "Class"
FEATURE_COLUMNS = ["Time", *[f"V{i}" for i in range(1, 29)], "Amount"]
SCALE_COLUMNS = ["Time", "Amount"]


@dataclass
class PreprocessSummary:
    raw_rows: int
    raw_columns: int
    duplicate_rows_removed: int
    duplicate_positive_rows_removed: int
    deduplicated_rows: int
    train_rows: int
    test_rows: int
    train_positive_rate: float
    test_positive_rate: float
    source_sha256: str
    random_state: int


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_source(frame: pd.DataFrame) -> None:
    expected = set(FEATURE_COLUMNS + [LABEL])
    missing = sorted(expected - set(frame.columns))
    unexpected = sorted(set(frame.columns) - expected)
    if missing or unexpected:
        raise ValueError(f"Unexpected Credit Card schema; missing={missing}, unexpected={unexpected}")
    if frame.empty:
        raise ValueError("Credit Card source is empty")
    if frame.isna().any().any():
        raise ValueError("Credit Card source contains missing values")
    labels = set(frame[LABEL].unique())
    if not labels.issubset({0, 1}) or labels != {0, 1}:
        raise ValueError(f"{LABEL} must contain both binary classes; got {sorted(labels)}")


def prepare_splits(frame: pd.DataFrame, random_state: int = 42) -> Tuple[pd.DataFrame, pd.DataFrame, PreprocessSummary]:
    """Deduplicate exact rows and create unscaled stratified splits.

    Exact-row deduplication is provisional; its impact is retained in metadata.
    """
    validate_source(frame)
    raw_rows, raw_columns = frame.shape
    duplicate_mask = frame.duplicated()
    duplicate_count = int(duplicate_mask.sum())
    duplicate_positive_count = int(frame.loc[duplicate_mask, LABEL].sum())
    clean = frame.drop_duplicates().reset_index(drop=True)
    features, labels = clean[FEATURE_COLUMNS], clean[LABEL]
    x_train, x_test, y_train, y_test = train_test_split(
        features, labels, test_size=0.2, stratify=labels, random_state=random_state
    )
    x_train, x_test = x_train.copy(), x_test.copy()
    # Resetting prevents source row number becoming an accidental model feature.
    train = pd.concat([x_train, y_train.rename(LABEL)], axis=1).reset_index(drop=True)
    test = pd.concat([x_test, y_test.rename(LABEL)], axis=1).reset_index(drop=True)
    summary = PreprocessSummary(
        raw_rows=raw_rows, raw_columns=raw_columns,
        duplicate_rows_removed=duplicate_count,
        duplicate_positive_rows_removed=duplicate_positive_count,
        deduplicated_rows=len(clean), train_rows=len(train), test_rows=len(test),
        train_positive_rate=float(train[LABEL].mean()), test_positive_rate=float(test[LABEL].mean()),
        source_sha256="", random_state=random_state,
    )
    return train, test, summary


def run(input_path: Path, output_dir: Path, random_state: int = 42) -> PreprocessSummary:
    train, test, summary = prepare_splits(pd.read_csv(input_path), random_state=random_state)
    summary.source_sha256 = sha256_file(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    train.to_parquet(output_dir / "cc_train.parquet", index=False)
    test.to_parquet(output_dir / "cc_test.parquet", index=False)
    (output_dir / "cc_preprocess_metadata.json").write_text(
        json.dumps(asdict(summary), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "raw" / "creditcard.csv")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument("--random-state", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(asdict(run(args.input, args.output_dir, args.random_state)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
