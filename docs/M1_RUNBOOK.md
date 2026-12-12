# M1 Credit Card baseline

Use Python 3.8 with the versions in `requirements.txt`. Install them only in an approved local environment. The raw dataset must be at `data/raw/creditcard.csv`.

Run `python -m unittest discover -s tests -v`, then `python src/preprocess_cc.py --output-dir data/processed/m1` and `python src/train_cc.py --train data/processed/m1/cc_train.parquet --test data/processed/m1/cc_test.parquet --output models/runs/m1-first`.

The output directory for training must be new. Review the preprocessing metadata and the report JSON; the report records data hashes, versions, validation results and one final test result. The saved model includes its scaling step. Preprocessing now stores unscaled data; do not mix older scaled Parquet files with this training workflow. The source CSV was not available in the audit copy, so real-data reproduction remains pending. Do not load pickle files from untrusted sources.
