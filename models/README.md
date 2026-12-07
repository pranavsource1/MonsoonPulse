# Forecast model artifacts

Run `python -m monsoon train` to create the validation-selected `registry.json`
and the model artifacts under `runs/`. The registry records validated input hashes,
the configuration and seed, training-fold scores, validation scores, and which
forecast to use for each state and lead. See [forecasting](../docs/forecasting.md).
Keep the generated files local and load joblib artifacts only from trusted runs.
