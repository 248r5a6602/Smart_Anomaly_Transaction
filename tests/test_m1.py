import unittest
import numpy as np
import pandas as pd
from src.preprocess_cc import FEATURE_COLUMNS, prepare_splits
from src.train_cc import features


class BaselineTests(unittest.TestCase):
    def test_split_and_duplicate_accounting(self):
        df = pd.DataFrame([{**{c: float(i + j) for j, c in enumerate(FEATURE_COLUMNS)}, 'Class': i % 2} for i in range(40)])
        df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        train, test, info = prepare_splits(df)
        self.assertEqual((len(train), len(test), info.duplicate_rows_removed), (32, 8, 1))
        self.assertAlmostEqual(train.Class.mean(), test.Class.mean())
        self.assertEqual(set(train.columns), set(FEATURE_COLUMNS + ['Class']))

    def test_index_is_not_a_feature(self):
        x, _ = features(pd.DataFrame({'Time': [1, 2], 'Amount': [3, 4], 'Class': [0, 1], '__index_level_0__': [9, 10]}))
        self.assertNotIn('__index_level_0__', x)

    def test_missing_source_column_rejected(self):
        with self.assertRaises(ValueError):
            prepare_splits(pd.DataFrame({'Class': [0, 1]}))

if __name__ == '__main__':
    unittest.main()
