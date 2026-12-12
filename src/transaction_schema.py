"""Version 1 contract for normalized transaction records."""

import pyarrow as pa
import pyarrow.compute as pc

SCHEMA_VERSION = "1.0"
TRANSACTION_SCHEMA = pa.schema(
    [
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("source_partition", pa.string(), nullable=False),
        pa.field("source_record_id", pa.string(), nullable=False),
        pa.field("event_time_kind", pa.string(), nullable=False),
        pa.field("event_time_local", pa.timestamp("us")),
        pa.field("event_offset", pa.float64()),
        pa.field("event_offset_unit", pa.string()),
        pa.field("amount", pa.decimal128(24, 8)),
        pa.field("currency", pa.string()),
        pa.field("is_fraud", pa.bool_()),
        pa.field("review_flag", pa.bool_()),
    ],
    metadata={b"transaction_schema_version": SCHEMA_VERSION.encode("ascii")},
)

# Each source specifies its permitted partitions and time representation.
SOURCE_RULES = {
    "credit_card": (("raw",), "relative", "second"),
    "ieee_cis": (("train", "test"), "relative", "second"),
    "paysim": (("raw",), "relative", "step"),
    "online_retail_ii": (("raw",), "local_datetime", None),
}
RECORD_KEY = ("source_dataset", "source_partition", "source_record_id")


def validate_transactions(table: pa.Table) -> None:
    """Raise ValueError for contract violations within one normalized table."""
    if not table.schema.equals(TRANSACTION_SCHEMA, check_metadata=True):
        raise ValueError("Expected canonical transaction schema and version")

    def reject(mask, message):
        if pc.any(mask).as_py():
            raise ValueError(message)

    for field in TRANSACTION_SCHEMA:
        if not field.nullable and table[field.name].null_count:
            raise ValueError(f"{field.name} contains nulls")

    source = table["source_dataset"]
    partition = table["source_partition"]
    kind = table["event_time_kind"]
    timestamp = table["event_time_local"]
    offset = table["event_offset"]
    unit = table["event_offset_unit"]
    fraud = table["is_fraud"]
    reject(pc.equal(pc.utf8_trim_whitespace(table["source_record_id"]), ""), "Blank source record ID")
    reject(pc.invert(pc.is_in(source, value_set=pa.array(list(SOURCE_RULES)))), "Unknown source dataset")
    reject(pc.invert(pc.is_in(kind, value_set=pa.array(["relative", "local_datetime", "unknown"]))), "Unknown time kind")
    reject(pc.and_(pc.is_valid(offset), pc.invert(pc.fill_null(pc.is_finite(offset), False))), "Non-finite time offset")

    relative = pc.equal(kind, "relative")
    local = pc.equal(kind, "local_datetime")
    for column, required in ((timestamp, local), (offset, relative), (unit, relative)):
        reject(pc.not_equal(pc.is_valid(column), required), "Time fields do not match event_time_kind")

    for name, (partitions, expected_kind, expected_unit) in SOURCE_RULES.items():
        rows = pc.equal(source, name)
        reject(pc.and_(rows, pc.invert(pc.is_in(partition, value_set=pa.array(partitions)))), f"Invalid partition for {name}")
        reject(pc.and_(rows, pc.invert(pc.is_in(kind, value_set=pa.array([expected_kind, "unknown"])))), f"Invalid time kind for {name}")
        if expected_unit:
            wrong_unit = pc.not_equal(pc.fill_null(unit, ""), expected_unit)
            reject(pc.and_(pc.and_(rows, relative), wrong_unit), f"Invalid relative time unit for {name}")

    unlabeled = pc.or_(pc.equal(source, "online_retail_ii"),
                       pc.and_(pc.equal(source, "ieee_cis"), pc.equal(partition, "test")))
    reject(pc.and_(unlabeled, pc.is_valid(fraud)), "Fraud label present for an unlabeled source or partition")
    reject(pc.and_(pc.invert(unlabeled), pc.is_null(fraud)), "Fraud label missing for a labeled source or partition")
    currency_ok = pc.match_substring_regex(pc.fill_null(table["currency"], ""), "^[A-Z]{3}$")
    reject(pc.and_(pc.is_valid(table["currency"]), pc.invert(currency_ok)), "Invalid currency code format")

    if table.num_rows and table.select(RECORD_KEY).group_by(list(RECORD_KEY)).aggregate([]).num_rows != table.num_rows:
        raise ValueError("Duplicate source record key")
