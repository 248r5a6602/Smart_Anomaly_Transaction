# M7 explainability guide

M7 explains saved predictions from M1, M4, M5 and M6. It preserves their models, thresholds and metrics.

| Output | How the explanation works | How to read it |
|---|---|---|
| Credit Card random forest and PaySim decision tree | Follow the actual decision paths. Attribute each parent-to-child score change to the feature used at that split. Average score changes across trees for the forest. | The root score plus the changes reconstructs the prediction. The result depends on the fitted tree paths and their split order. |
| IEEE-CIS logistic regression | Multiply each transformed feature by its coefficient. Group encoded categories back under the original feature. | The intercept plus these changes gives the log-odds. Applying the logistic function gives the score. A contribution is on the log-odds scale. |
| Credit Card and Retail anomaly scores | Change one feature at a time to its median in the fitting window and rescore. | The difference shows sensitivity for that example and that replacement. Changes are nonadditive. Replacing a single value can create an unusual combination, so it does not establish a cause. |
| Retail forecast | List the four earlier observations for the matching weekday and take their arithmetic mean. | The four dated inputs reconstruct the saved forecast. |

Fraud examples are the available correct alert, false alert and missed fraud closest to each model's alert cutoff. Examples near the boundary illustrate how the model decides and can share scores. They do not estimate global feature importance or model performance. The model scores are uncalibrated. Credit Card V1–V28 are anonymized features, so their score contributions have no supplied business interpretation.

## Examples for a demo

- **PaySim.** The illustrated correct and false alerts land at the same decision tree score. Amount and transaction type are sufficient for following the decision path in each case, but the model cannot distinguish those two outcomes.
- **Retail anomaly.** On 2011-12-09, the score was 0.702. Replacing only the positive line value with the fitting-period median lowered the score to 0.384, below the 0.517 cutoff. This is a model sensitivity check. The observed day retains its original alert.
- **Retail forecast.** The example forecast for 2011-12-09 used 2,880, 3,125, 2,920 and 4,089 invoice lines on the previous four Fridays. Their mean is 3,253.5 lines. The example uses the 2011-12-08 forecast origin.

## Reproduce the explanations

```powershell
python -m unittest discover -s tests -v
python -m src.explain_results --output models/runs/m7-repeat/explanations.json
```

Run from the repository root with the existing milestone artifacts and dependencies. The script requires the local M1, M4, M5 and M6 runs and checks source hashes for the model cases. Use a fresh output path. Only use trusted saved model files. The JSON contains selected local explanations without customer identifiers or transaction keys.
