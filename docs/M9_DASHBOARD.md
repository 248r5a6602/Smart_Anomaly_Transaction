# M9 dashboard

From the project root, start the same local service used for the M8 API.

```powershell
python -m src.local_api --port 8000
```

Open [the local dashboard](http://127.0.0.1:8000/dashboard). The working copy needs the dependencies and saved M1, M4, M5, M6 and M7 artifacts described in [the API guide](M8_API.md). The dashboard and API share one loopback address. No browser packages or CDN assets are required. Stop the service with Ctrl+C.

- **Retail forecast:** switch between invoice-line volume and net line value. The chart compares actuals with saved predictions for the eight holdout weeks. **View holdout values** opens the underlying data table.
- **Try a prediction:** select any of the five models and submit the prefilled inputs or your own values. Retail can start from a verified M7 case, while the other forms start with synthetic example inputs. The result shows the model score and alert cutoff.
- **Fraud, anomaly and explanation panels:** see the saved benchmark metrics, alert counts and selected M7 examples. Fraud metrics refer to source-specific holdouts. Anomaly alerts are review signals, and the historical Retail forecast is evaluated on recorded workbook activity.

Data comes from the versioned API. `GET /v1/forecast/backtest` exposes the 112 saved holdout rows across the two targets. It complements `GET /v1/forecast`, which returns the separate historical seven-day example.
