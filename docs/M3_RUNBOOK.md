# M3 dataset adapters

Run from the project root with the pinned dependencies in `requirements.txt`.

```powershell
python -m unittest discover -s tests -v
python -m src.ingest_transactions --output data/processed/m3-v1
python -m src.verify_ingestion data/processed/m3-v1
```

Use a new output directory for each run. Add `--source credit_card paysim` (or other listed source names) to run a subset. The default raw path is `data/raw`, and `--raw` can select another local copy. A successful run ends with a `manifest.json` and one canonical and one source-feature Parquet file per partition. A directory without a manifest is incomplete. Malformed rows stop the run. Fully blank Retail worksheet rows are counted separately from data rows.

CSV feature columns retain source text as read, with blanks represented as null. That feature layer includes raw time and amount values, and it requires feature selection and typing before modelling. Retail features preserve typed dates, quantities and prices. The canonical amount uses eight decimal places with half-even rounding and the manifest counts changes. Currency is null across the supplied inputs because its provenance has yet to be established. Retail uses the workbook's `Price` and `Quantity` for signed line value, and the review flag identifies a C-prefixed invoice or negative quantity. IEEE-CIS identity records are left-joined by unique transaction ID within each partition. The submission template is excluded from ingestion.

These outputs are local. Dataset redistribution rights were not independently confirmed, so the handoff contains source code, tests and aggregate run metadata. The M1 split and model remain separate from the M3 canonical inputs.
