import unittest
from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from src.transaction_schema import TRANSACTION_SCHEMA, validate_transactions


class TransactionSchemaTests(unittest.TestCase):
    def row(self, **overrides):
        return {
            "source_dataset": "credit_card", "source_partition": "raw",
            "source_record_id": "1", "event_time_kind": "relative",
            "event_offset": 0.0, "event_offset_unit": "second",
            "amount": Decimal("10.50"), "is_fraud": False, **overrides,
        }

    def validate(self, *rows):
        validate_transactions(pa.Table.from_pylist(list(rows), schema=TRANSACTION_SCHEMA))

    def test_all_sources_and_signed_retail_amount(self):
        self.validate(
            self.row(),
            self.row(source_dataset="paysim", event_offset_unit="step", review_flag=True),
            self.row(source_dataset="ieee_cis", source_partition="train", is_fraud=True),
            self.row(source_dataset="ieee_cis", source_partition="test", is_fraud=None),
            self.row(source_dataset="online_retail_ii", event_time_kind="local_datetime",
                     event_time_local=datetime(2010, 1, 1), event_offset=None,
                     event_offset_unit=None, amount=Decimal("-2.00"), is_fraud=None),
        )

    def test_label_rules_keep_unknown_distinct_from_false(self):
        for bad in (self.row(is_fraud=None),
                    self.row(source_dataset="ieee_cis", source_partition="test")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Fraud label"):
                self.validate(bad)

    def test_schema_version_and_key(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.validate(self.row(), self.row())
        table = pa.Table.from_pylist([self.row()], schema=TRANSACTION_SCHEMA)
        with self.assertRaisesRegex(ValueError, "version"):
            validate_transactions(table.replace_schema_metadata(None))

    def test_invalid_time_and_currency(self):
        for bad, message in (
            (self.row(event_offset=float("inf")), "Non-finite"),
            (self.row(event_time_local=datetime(2010, 1, 1)), "Time fields"),
            (self.row(event_offset_unit="step"), "relative time unit"),
            (self.row(currency="usd"), "currency"),
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, message):
                self.validate(bad)

    def test_parquet_preserves_contract(self):
        table = pa.Table.from_pylist([self.row()], schema=TRANSACTION_SCHEMA)
        sink = pa.BufferOutputStream()
        pq.write_table(table, sink)
        restored = pq.read_table(pa.BufferReader(sink.getvalue()))
        validate_transactions(restored)
        self.assertTrue(table.equals(restored, check_metadata=True))
