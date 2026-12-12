"""Select a baseline using validation, then evaluate once on held-out test."""
import argparse
import hashlib
import json
import pickle
import platform
from pathlib import Path

import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]


def features(frame):
    if 'Class' not in frame or set(frame.Class.unique()) != {0, 1}:
        raise ValueError('Class must contain both binary labels')
    return frame.drop(columns=['Class', '__index_level_0__'], errors='ignore'), frame.Class


def models():
    def pipeline(model):
        transform = ColumnTransformer([('scale', StandardScaler(), ['Time', 'Amount'])], remainder='passthrough')
        return make_pipeline(transform, model)
    return {'logistic_regression': pipeline(LogisticRegression(max_iter=1000, class_weight='balanced', random_state=42)),
            'random_forest': pipeline(RandomForestClassifier(n_estimators=200, class_weight='balanced_subsample', random_state=42, n_jobs=-1))}


def metrics(y, p, threshold):
    pred = p >= threshold
    return {'average_precision': float(average_precision_score(y, p)), 'roc_auc': float(roc_auc_score(y, p)),
            'precision': float(precision_score(y, pred, zero_division=0)), 'recall': float(recall_score(y, pred, zero_division=0)),
            'f1': float(f1_score(y, pred, zero_division=0)), 'threshold': float(threshold)}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def run(train_path, test_path, output):
    x, y = features(pd.read_parquet(train_path))
    fit_x, val_x, fit_y, val_y = train_test_split(x, y, test_size=.2, stratify=y, random_state=42)
    results = {}
    for name, model in models().items():
        model.fit(fit_x, fit_y)
        p = model.predict_proba(val_x)[:, 1]
        threshold = max((i / 100 for i in range(5, 96)), key=lambda t: f1_score(val_y, p >= t, zero_division=0))
        results[name] = metrics(val_y, p, threshold)
    selected = max(results, key=lambda name: results[name]['average_precision'])
    model = models()[selected]
    model.fit(x, y)
    test_x, test_y = features(pd.read_parquet(test_path))
    if list(x.columns) != list(test_x.columns):
        raise ValueError('Train and test feature columns differ')
    report = {'selection': 'validation average precision', 'validation': results, 'selected_model': selected,
              'test': metrics(test_y, model.predict_proba(test_x)[:, 1], results[selected]['threshold']),
              'train_sha256': digest(train_path), 'test_sha256': digest(test_path), 'python': platform.python_version(),
              'pandas': pd.__version__, 'scikit_learn': sklearn.__version__, 'random_state': 42}
    output.mkdir(parents=True, exist_ok=False)
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    with (output / 'model.pkl').open('wb') as f:
        pickle.dump(model, f)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train', type=Path, default=ROOT / 'data/processed/cc_train.parquet')
    parser.add_argument('--test', type=Path, default=ROOT / 'data/processed/cc_test.parquet')
    parser.add_argument('--output', type=Path, required=True, help='New run directory; must not already exist')
    args = parser.parse_args()
    print(json.dumps(run(args.train, args.test, args.output), indent=2))
