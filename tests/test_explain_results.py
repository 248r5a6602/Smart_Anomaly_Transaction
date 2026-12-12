import unittest

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier

from src.explain_results import explain_fraud


class FraudExplanationTests(unittest.TestCase):
    def test_tree_forest_and_logistic_explanations_reconstruct_scores(self):
        rows = pd.DataFrame({"amount": [1, 2, 3, 4, 5, 6], "category": ["A", "A", "B", "B", "A", "B"]})
        labels = np.array([0, 0, 0, 1, 1, 1])
        for estimator in (LogisticRegression(), DecisionTreeClassifier(random_state=4),
                          RandomForestClassifier(n_estimators=5, random_state=4)):
            with self.subTest(estimator=type(estimator).__name__):
                preprocessor = ColumnTransformer([("category", OneHotEncoder(), ["category"])],
                                                 remainder="passthrough")
                model = make_pipeline(preprocessor, estimator).fit(rows, labels)
                for i in range(len(rows)):
                    explanation = explain_fraud(model, rows.iloc[[i]])
                    self.assertAlmostEqual(explanation["model_score"], explanation["reconstructed_score"], places=12)
                    self.assertEqual(set(explanation["feature_contributions"]), {"category", "amount"})
