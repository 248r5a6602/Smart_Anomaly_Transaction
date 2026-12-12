"""Normalize the four local transaction datasets into versioned Parquet pairs."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal, ROUND_HALF_EVEN
from itertools import islice
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from src.transaction_schema import RECORD_KEY, SCHEMA_VERSION, TRANSACTION_SCHEMA, validate_transactions

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("credit_card", "paysim", "ieee_cis", "online_retail_ii")
AMOUNT_QUANTUM = Decimal("0.00000001")
RETAIL_COLUMNS = ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country")
RETAIL_TYPES = (pa.string(), pa.string(), pa.string(), pa.int64(), pa.timestamp("us"), pa.float64(), pa.string(), pa.string())


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def csv_rows(stack, path, required):
    reader = csv.reader(stack.enter_context(path.open(encoding="utf-8-sig", newline="")), strict=True)
    header = next(reader, [])
    if not set(required).issubset(header) or len(set(header)) != len(header):
        raise ValueError(f"Invalid header in {path.name}")

    def rows():
        for ordinal, cells in enumerate(reader, 1):
            if len(cells) != len(header):
                raise ValueError(f"Invalid column count in {path.name}, data row {ordinal}")
            yield ordinal, cells

    return header, rows()


def binary(value):
    if value not in ("0", "1"):
        raise ValueError("Expected a source label encoded as 0 or 1")
    return value == "1"


def amount(value, stats):
    if value is None or value == "":
        return None
    number = Decimal(value)
    rounded = number.quantize(AMOUNT_QUANTUM, rounding=ROUND_HALF_EVEN)
    stats["amounts_rounded"] += number != rounded
    return rounded


def relative_row(source, partition, key, offset, unit, value, fraud, review):
    return (source, partition, key, "relative" if offset != "" else "unknown",
            None, float(offset) if offset != "" else None, unit if offset != "" else None,
            value, None, fraud, review)


def csv_source(stack, source, partition, files, stats):
    mappings = {
        "credit_card": ("Time", "Amount", "Class", None, "second"),
        "paysim": ("step", "amount", "isFraud", "isFlaggedFraud", "step"),
        "ieee_cis": ("TransactionDT", "TransactionAmt", "isFraud" if partition == "train" else None, None, "second"),
    }
    time_col, amount_col, label_col, review_col, unit = mappings[source]
    id_col = "TransactionID" if source == "ieee_cis" else None
    header, transactions = csv_rows(stack, files[0], filter(None, (id_col, time_col, amount_col, label_col, review_col)))
    indices = {name: i for i, name in enumerate(header)}
    identities = {}
    identity_cols = []
    if id_col:
        id_header, id_rows = csv_rows(stack, files[1], [id_col])
        id_index = id_header.index(id_col)
        identity_cols = [f"identity_{name.replace('-', '_')}" for name in id_header if name != id_col]
        if len(set(identity_cols)) != len(identity_cols):
            raise ValueError("Identity headers collide after normalization")
        for _, cells in id_rows:
            key = cells[id_index]
            if not key.strip() or key in identities:
                raise ValueError(f"Invalid or duplicate identity key in {files[1].name}")
            identities[key] = tuple(cells[:id_index] + cells[id_index + 1:])
        stats["identity_input_rows"] = len(identities)

    seen = set()
    matched = set()
    blank_identity = (None,) * len(identity_cols)
    label_columns = {"Class", "isFraud", "isFlaggedFraud"}
    feature_indices = [i for i, name in enumerate(header) if name not in label_columns]
    fields = [pa.field(f"raw_{header[i]}", pa.string()) for i in feature_indices]
    fields += [pa.field(name, pa.string()) for name in identity_cols]

    def rows():
        for ordinal, cells in transactions:
            key = cells[indices[id_col]] if id_col else f"{files[0].name}:{ordinal}"
            identity = blank_identity
            if id_col:
                if key in seen:
                    raise ValueError(f"Duplicate transaction key in {files[0].name}, data row {ordinal}")
                seen.add(key)
                if key in identities:
                    matched.add(key)
                    identity = identities[key]
            fraud = binary(cells[indices[label_col]]) if label_col else None
            review = binary(cells[indices[review_col]]) if review_col else None
            canon = relative_row(source, partition, key, cells[indices[time_col]], unit,
                                 amount(cells[indices[amount_col]], stats), fraud, review)
            yield canon, tuple(cells[i] or None for i in feature_indices) + tuple(cell or None for cell in identity)
        if id_col:
            stats["identity_matches"] = len(matched)
            stats["identity_unmatched_rows"] = len(identities) - len(matched)

    return fields, rows()


def retail_source(stack, path, stats):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    stack.callback(book.close)
    fields = [pa.field(f"raw_{name}", kind) for name, kind in zip(RETAIL_COLUMNS, RETAIL_TYPES)]

    def rows():
        for sheet in book.worksheets:
            values = sheet.values
            header = next(values, ())
            if len(set(header)) != len(header) or not set(RETAIL_COLUMNS).issubset(header):
                raise ValueError(f"Unexpected retail headers in {sheet.title}")
            indices = [header.index(name) for name in RETAIL_COLUMNS]
            for ordinal, cells in enumerate(values, 1):
                if all(value is None for value in cells):
                    stats["blank_workbook_rows"] += 1
                    continue
                invoice, stock, description, quantity, event, price, customer, country = (
                    cells[index] for index in indices
                )
                if event is not None and not isinstance(event, datetime):
                    raise ValueError(f"Unexpected invoice date in {sheet.title}, data row {ordinal}")
                value = None if quantity is None or price is None else Decimal(quantity) * Decimal(str(price))
                review = (str(invoice).upper().startswith("C") or (quantity is not None and quantity < 0)
                          if invoice is not None or quantity is not None else None)
                stats[f"sheet:{sheet.title}"] += 1
                canon = ("online_retail_ii", "raw", f"{path.name}:{sheet.title}:{ordinal}",
                         "local_datetime" if event is not None else "unknown", event, None, None,
                         amount(value, stats), None, None, review)
                as_text = lambda value: None if value is None else str(value)
                yield canon, (as_text(invoice), as_text(stock), as_text(description), quantity,
                              event, price, as_text(customer), as_text(country))

    return fields, rows()


def table_from_rows(rows, schema):
    return pa.Table.from_arrays(
        [pa.array(values, type=field.type) for values, field in zip(zip(*rows), schema)],
        schema=schema,
    )


def write_partition(source, partition, files, output, batch_size):
    stats = Counter(rows_read=0, rows_written=0, rejected_rows=0, positive_fraud_labels=0,
                    null_fraud_labels=0, review_flags=0, amounts_rounded=0)
    name = f"{source}_{partition}"
    canonical_path = output / f"{name}.parquet"
    feature_path = output / f"{name}_features.parquet"
    with ExitStack() as stack:
        if source == "online_retail_ii":
            fields, rows = retail_source(stack, files[0], stats)
        else:
            fields, rows = csv_source(stack, source, partition, files, stats)
        feature_schema = pa.schema([TRANSACTION_SCHEMA.field(key) for key in RECORD_KEY] + fields)
        canonical_writer = stack.enter_context(pq.ParquetWriter(canonical_path, TRANSACTION_SCHEMA, compression="zstd"))
        feature_writer = stack.enter_context(pq.ParquetWriter(feature_path, feature_schema, compression="zstd"))
        while True:
            batch = list(islice(rows, batch_size))
            if not batch:
                break
            canonical, features = zip(*batch)
            table = table_from_rows(canonical, TRANSACTION_SCHEMA)
            validate_transactions(table)
            canonical_writer.write_table(table)
            feature_writer.write_table(table_from_rows(
                [row[:3] + values for row, values in zip(canonical, features)], feature_schema))
            stats["rows_read"] += len(batch)
            stats["rows_written"] += len(batch)
            stats["positive_fraud_labels"] += sum(row[9] is True for row in canonical)
            stats["null_fraud_labels"] += table["is_fraud"].null_count
            stats["review_flags"] += sum(row[10] is True for row in canonical)
    if not stats["rows_written"]:
        raise ValueError(f"No transaction records in {name}")
    for path in (canonical_path, feature_path):
        if pq.read_metadata(path).num_rows != stats["rows_written"]:
            raise ValueError(f"Row count mismatch for {path.name}")
    return {"source": source, "partition": partition, **stats,
            "canonical": canonical_path.name, "features": feature_path.name}


def source_inputs(raw, source):
    if source == "credit_card":
        return [("raw", [raw / "creditcard.csv"])]
    if source == "paysim":
        matches = sorted(raw.glob("PS_*_log.csv"))
        if len(matches) != 1:
            raise ValueError("Expected exactly one PS_*_log.csv")
        return [("raw", matches)]
    if source == "online_retail_ii":
        return [("raw", [raw / "online_retail_II.xlsx"])]
    folder = raw / "ieee-fraud-detection"
    return [(part, [folder / f"{part}_transaction.csv", folder / f"{part}_identity.csv"])
            for part in ("train", "test")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", choices=SOURCES, nargs="+", default=SOURCES)
    parser.add_argument("--batch-size", type=int, default=10000)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = {"adapter_version": "1.0", "schema_version": SCHEMA_VERSION, "partitions": []}
    for source in dict.fromkeys(args.source):
        for partition, files in source_inputs(args.raw, source):
            inputs = {path.relative_to(args.raw).as_posix(): digest(path) for path in files}
            print(f"Processing {source}/{partition}", flush=True)
            summary = write_partition(source, partition, files, args.output, args.batch_size)
            if any(digest(path) != inputs[path.relative_to(args.raw).as_posix()] for path in files):
                raise ValueError(f"Input changed during {source}/{partition} ingestion")
            manifest["partitions"].append({**summary, "input_sha256": inputs})
            print(json.dumps(summary), flush=True)
    # A manifest is published only after all selected partitions finish.
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
