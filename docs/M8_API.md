# M8 local backend API

From the repository root, with the dependencies in `requirements.txt` and the local M1, M4, M5, M6 and M7 artifacts available, run:

```powershell
python -m src.local_api --port 8000
```

The service listens at `http://127.0.0.1:8000`. It uses Python's built-in HTTP server so the existing offline environment can run it. The service is intended for a single-machine demo and for the M9 dashboard. It loads five local model files at startup. Use trusted copies of those files and stop the service with Ctrl+C.

| Method and path | Response |
|---|---|
| `GET /` | Route catalog and available sources |
| `GET /health` | Service version and loaded-model count |
| `GET /v1/reports/{report_name}` | Saved evaluation report for a name in the route catalog |
| `GET /v1/forecast` | The fourteen saved historical forecast rows for the two Retail targets |
| `GET /v1/explanations` | The verified M7 explanation examples |
| `POST /v1/fraud/{source}` | Fraud score, threshold, model name and alert flag |
| `POST /v1/anomaly/{source}` | Anomaly score, threshold, model name and alert flag |

Prediction inputs are JSON objects with the following exact fields. Numeric fields must be finite. The fraud decision uses score greater than or equal to the cutoff, while the anomaly decision requires a score strictly above the cutoff.

| Prediction | Fields |
|---|---|
| Credit Card fraud, `credit_card` | `Time`, `Amount`, and `V1` through `V28`. `Time` is elapsed seconds. |
| PaySim fraud, `paysim` | `amount` and a known `transaction_category`, for example `TRANSFER` |
| IEEE-CIS fraud, `ieee_cis` | `amount` and a known `transaction_category` from product code, for example `W` |
| Credit Card anomaly, `credit_card` | `amount` and `V1` through `V28` |
| Retail anomaly, `online_retail_ii` | Positive integer `line_count`, nonnegative `positive_line_value` and `median_absolute_line_value` |

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/v1/fraud/paysim -Method Post -ContentType application/json -Body '{"amount":100,"transaction_category":"TRANSFER"}'
Invoke-RestMethod http://127.0.0.1:8000/v1/forecast
```

Responses return an `error` message for invalid inputs. Typical statuses include 400 for malformed JSON, 404 for an unknown route, 413 for an unacceptable body size, 415 for a non-JSON media type and 422 when fields or categories are invalid. Request bodies are limited to 16 KiB. Predictions use fixed models and thresholds from the saved runs. Forecasts and explanation examples come from saved historical artifacts. Model scores are uncalibrated.
