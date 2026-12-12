# M4 fraud modelling

The PaySim and IEEE-CIS benchmarks read the verified M3 tables. Each uses amount and one transaction category available at scoring time: PaySim transaction type or IEEE-CIS product code. Relative time orders the data and is excluded from inputs. The models also exclude IDs, balances, review flags, identity data and all labels as inputs. Credit Card retains the M1 reference result.

Start from the project root with the dependencies in `requirements.txt` and a completed M3 output set. Use a fresh output directory for each run.

```powershell
python -m unittest discover -s tests -v
python -m src.fraud_benchmarks --source ieee_cis --output models/runs/m4-ieee
python -m src.fraud_benchmarks --source paysim --output models/runs/m4-paysim
```

Use `--input` to point to another verified M3 output directory. The script uses approximate 60/20/20 chronological windows. Transactions with equal time offsets stay together. IEEE-CIS uses only the labeled source train partition. Its final chronological window is the benchmark holdout. The separate competition test file has unknown labels. Retail is outside supervised fraud evaluation because it has no source fraud labels.

Logistic regression and a shallow decision tree fit on the first window. Validation average precision selects the model, and validation F1 selects its threshold. The fit model and threshold stay fixed for holdout evaluation. The run records dataset hashes, feature choices, time boundaries, class counts, versions, confusion counts and candidate metrics. The saved model expects a table with `amount` and `transaction_category`. The report records the alert threshold separately. The scores are uncalibrated.

Compare each result with the fraud prevalence in its own holdout. The sources represent different data and the M1 reference uses a different split protocol. Further improvement should use a fresh evaluation plan for these already scored holdouts. Pickle models are local artifacts and should be loaded only from a trusted run.
