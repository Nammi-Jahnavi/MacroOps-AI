# Synthetic SLA-risk training experiment

This is an isolated research experiment. It reads the generated
`feature_snapshots.csv` and `sla_labels.csv`, joins by `order_id`, excludes
censored rows, and uses exactly the eight numeric features in
`INITIAL_FEATURES`. It does not connect to PostgreSQL or alter application
workflows.

Run from `backend` with the project virtual environment:

```powershell
python -m ml.train_sla_risk
```

The script requires the audited 4,957 joined labeled rows and expected class
counts. It sorts by `prediction_at`, splitting chronologically into 70% train,
15% validation, and 15% test. Logistic Regression is scaled; the
Gradient-Boosted Tree is not. Both are compared on validation F1 at the fixed
0.5 threshold. The selected model is refit on train plus validation and
evaluated once on the final test partition. The test set is not used for model
selection or threshold tuning.

Results and the selected experimental model are written to
`ml/experiments/sla_risk_synthetic_v1_seed_20261210`. Existing output paths are
never overwritten. Use a new `--output-dir` for another run.

All records and features are synthetic. Metrics are for pipeline evaluation
only; the model is not validated for production use.
