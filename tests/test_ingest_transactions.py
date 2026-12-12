import csv
import tempfile
import unittest
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pyarrow.parquet as pq

from src.ingest_transactions import RETAIL_COLUMNS, retail_source, write_partition


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(rows)


class AdapterTests(unittest.TestCase):
    def test_retail_accepts_numeric_cells_in_text_columns(self):
        sheet = Mock(title="Year fixture")
        sheet.values = iter([RETAIL_COLUMNS, ("C1", 13, 42, -2, datetime(2010, 1, 1), 3.0, None, "UK")])
        workbook = Mock(worksheets=[sheet])
        with patch("openpyxl.load_workbook", return_value=workbook), ExitStack() as stack:
            _, rows = retail_source(stack, Path("fixture.xlsx"), Counter())
            canonical, feature = next(rows)
            self.assertEqual(feature[2], "42")
            self.assertEqual(canonical[7], -6)
            self.assertIsNone(canonical[9])
            self.assertTrue(canonical[10])

    def test_ieee_test_left_join_preserves_unmatched_transaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            txn, identity = root / "test_transaction.csv", root / "test_identity.csv"
            write_csv(txn, [("TransactionID", "TransactionDT", "TransactionAmt"),
                            ("10", "2", "3.25"), ("11", "3", "4")])
            write_csv(identity, [("TransactionID", "id-01"), ("10", "known"), ("20", "orphan")])
            result = write_partition("ieee_cis", "test", [txn, identity], root, 1)
            canonical = pq.read_table(root / result["canonical"])
            features = pq.read_table(root / result["features"])
            self.assertEqual(canonical["is_fraud"].to_pylist(), [None, None])
            self.assertEqual(features["identity_id_01"].to_pylist(), ["known", None])
            self.assertEqual(result["identity_matches"], 1)
            self.assertEqual(result["identity_unmatched_rows"], 1)

    def test_ieee_detects_duplicates_across_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            txn, identity = root / "train_transaction.csv", root / "train_identity.csv"
            write_csv(txn, [("TransactionID", "TransactionDT", "TransactionAmt", "isFraud"),
                            ("10", "2", "3.25", "0"), ("10", "3", "4", "1")])
            write_csv(identity, [("TransactionID", "id_01")])
            with self.assertRaisesRegex(ValueError, "Duplicate transaction key"):
                write_partition("ieee_cis", "train", [txn, identity], root, 1)

    def test_paysim_distinguishes_fraud_and_review_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            txn = root / "PS_fixture_log.csv"
            write_csv(txn, [("step", "amount", "isFraud", "isFlaggedFraud", "type"),
                            ("7", "3.255000009", "0", "1", "TRANSFER")])
            result = write_partition("paysim", "raw", [txn], root, 1)
            row = pq.read_table(root / result["canonical"]).to_pylist()[0]
            self.assertFalse(row["is_fraud"])
            self.assertTrue(row["review_flag"])
            self.assertEqual(row["event_offset_unit"], "step")
            self.assertEqual(result["amounts_rounded"], 1)
