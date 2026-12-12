"""Verify stored M3 pairs against the ingestion manifest."""
import json
import sys
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

from src.transaction_schema import RECORD_KEY, TRANSACTION_SCHEMA


def count_true(array):
    return pc.sum(pc.cast(array, "int64")).as_py() or 0


def verify(root):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for partition in manifest["partitions"]:
        canonical = pq.ParquetFile(root / partition["canonical"])
        features = pq.ParquetFile(root / partition["features"])
        assert canonical.schema_arrow.equals(TRANSACTION_SCHEMA, check_metadata=True)
        assert canonical.metadata.num_rows == features.metadata.num_rows == partition["rows_read"]
        assert canonical.metadata.num_row_groups == features.metadata.num_row_groups
        positive = missing = reviews = negative = 0
        is_retail = partition["source"] == "online_retail_ii"
        for row_group in range(canonical.metadata.num_row_groups):
            table = canonical.read_row_group(row_group)
            columns = list(RECORD_KEY) + (["raw_Quantity", "raw_Price"] if is_retail else [])
            raw = features.read_row_group(row_group, columns=columns)
            assert table.select(RECORD_KEY).equals(raw.select(RECORD_KEY))
            if is_retail:
                for value, quantity, price in zip(table["amount"].to_pylist(),
                                                  raw["raw_Quantity"].to_pylist(), raw["raw_Price"].to_pylist()):
                    expected = None if quantity is None or price is None else (
                        Decimal(quantity) * Decimal(str(price))).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
                    assert value == expected, "Retail line value differs from quantity times price"
            positive += count_true(table["is_fraud"])
            missing += table["is_fraud"].null_count
            reviews += count_true(table["review_flag"])
            negative += count_true(pc.less(table["amount"], 0))
        assert positive == partition["positive_fraud_labels"]
        assert missing == partition["null_fraud_labels"]
        assert reviews == partition["review_flags"]
        print(partition["canonical"], partition["rows_read"], "matched rows,", negative, "negative amounts", flush=True)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
