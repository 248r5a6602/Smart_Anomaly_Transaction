# Transaction data architecture and dictionary

Version 1.0 is the contract for normalized records. Adapters read the original files, produce canonical Parquet tables, and keep source-specific features in separate tables keyed by the same source record key. Consumers choose a dataset and task before using features or labels. Source files, M1's model inputs, and canonical tables are separate layers.

| Field | Arrow type | Meaning |
|---|---|---|
| `source_dataset` | string, required | One of `credit_card`, `ieee_cis`, `paysim`, `online_retail_ii`. |
| `source_partition` | string, required | IEEE-CIS uses `train` or `test` as supplied. Other sources use `raw`. Experiment splits are tracked separately. |
| `source_record_id` | string, required | Native transaction ID where available and unique, or a file/sheet-qualified, one-based data-row ordinal assigned before filtering. Synthetic IDs are stable for the same input version. |
| `event_time_kind` | string, required | `relative`, `local_datetime`, or `unknown`. |
| `event_time_local` | timestamp[us], nullable | Source wall-clock datetime without an inferred timezone. Set only for `local_datetime`. |
| `event_offset` | float64, nullable | Finite source offset, populated only for `relative`. Compare within the same source and reference frame. |
| `event_offset_unit` | string, nullable | `second` for Credit Card and IEEE-CIS, `step` for PaySim. Populated alongside the offset. |
| `amount` | decimal(24,8), nullable | Source amount or documented derived line value. Preserve sign, record any rounding, and keep original precision in source-specific data. |
| `currency` | string, nullable | Three uppercase letters where supported by source evidence. Leave unknown currency null. The validator checks format only. |
| `is_fraud` | boolean, nullable | Source fraud label. Required for labeled sources and IEEE-CIS train. Null for IEEE-CIS test and Online Retail II. False is an explicit negative label. |
| `review_flag` | boolean, nullable | Dataset-specific review signal with documented meaning. It is independent of the fraud label. |

The composite key is dataset, source partition, and source record ID. The validator checks uniqueness within the table passed to it. Chunked adapters must also enforce uniqueness across chunks before publication. Arrow metadata carries the schema version. An adapter run manifest should record input filenames and SHA-256 hashes, adapter and schema versions, row counts in and out, rejects and their reasons, and output locations. A run or snapshot ID in that manifest scopes uniqueness across source versions.

## Implemented source mappings

| Source | Key and time | Amount, labels and extensions |
|---|---|---|
| Credit Card | Raw row ordinal and `Time` in elapsed seconds | `Amount`, `Class`; keep `V1`–`V28` in a feature table. M1 stays on its current, independently verified inputs. |
| IEEE-CIS | `TransactionID` within its source partition and relative `TransactionDT` | `TransactionAmt`; `isFraud` only on train. Left-join identity by `TransactionID` within each partition after validating identity key uniqueness. Normalize train underscore and test hyphen identity headers explicitly. The sample submission is a template. |
| PaySim | Raw row ordinal and `step` | `amount`, `isFraud`; map `isFlaggedFraud` to the source review flag. Keep `type` as transaction type and keep account/balance fields source-specific. Evaluate those fields for leakage before modelling. |
| Online Retail II | Sheet plus row ordinal, with `InvoiceDate` retained as a local datetime | Signed line value = `Quantity` × `Price`. A C-prefixed invoice or negative quantity sets the review flag. Fraud labels are null. |

Online Retail II has two worksheets, `Year 2009-2010` and `Year 2010-2011`, with matching source headers. The runbook documents input locations, output pairs, and manifest verification. Dataset redistribution rights remain unconfirmed.
