# District rainfall forecasts

Train the pilot after a full IMD preprocessing and phase run. The defaults load the latest completed runs. For reproducible evaluation, set `--data-run` and `--phase-run` to the same directories used when training.

```powershell
.\.venv\Scripts\python.exe -m monsoon train
.\.venv\Scripts\python.exe -m monsoon evaluate
.\.venv\Scripts\python.exe -m monsoon forecast --district karnataka/mysuru --as-of 2021-08-01
```

The models use CPU builds and can run without a GPU. Training can take several minutes. For additional states, first include them in the preprocessing and state-level detection runs. Train with `--states all` or supply names explicitly, and choose a separate `--registry` path if you want to retain the pilot registry.

## Targets and evaluation

Each forecast originates at the end of a district's issue date and predicts daily district-mean rainfall at each lead from one through seven days. Training uses issue dates from May through November. The validation and test tables score June–September targets. Missing targets are excluded, and neither training nor evaluation uses targets that cross a split boundary.

The pilot uses 2000–2018 for training, 2019–2021 for validation and 2022–2025 for the final test. An expanding-window search compares candidate settings on 2015 and 2018, each fit using only earlier years. The feature scaler and daily climatology are refit at each cutoff. Training joins the Phase 2 out-of-fold state phases, retaining an unknown category during the warm-up years. Validation and test use phase results from the fit through 2018. An explicit feature list excludes future outcomes and Phase 2 reference labels.

Models pool districts in the selected states and predict each horizon directly. Validation MAE chooses one of the five candidates for each state and lead, including baselines. The registry records the frozen choice, seed, input fingerprints, validation metrics, and the settings and scores from the training folds. The test command writes separate reports without changing the registry. A completed test report is cached by training run ID.

## Model outputs

| Candidate | Point used for MAE | Interval | Heavy-rain probability |
| --- | --- | --- | --- |
| Climatology | Mean for the district and target calendar day in training years | Empirical training percentiles | Empirical training event frequency |
| Persistence | Last observed rainfall as of the issue date | Training residual percentiles by lead | Empirical frequency that a training residual would put the prediction above the threshold |
| Random Forest | Median of tree predictions | Percentiles across trees | Mean event rate in predicted leaves |
| XGBoost | Median from the quantile objective | Separate quantile objective for each lead | Binary logistic model for each lead |
| LSTM | Median from a pinball-loss head | Joint quantile heads across leads | Sigmoid output trained on observed exceedances |

The low, median, and high values correspond to the 10th, 50th, and 90th percentiles. The reports show empirical coverage and interval width. Quantiles and event probabilities are estimates from the fitted models. An interval built from forest tree means captures tree disagreement, which can be narrower than the observed outcomes.

The learned models fit rainfall in `log1p` units and forecast in millimetres. This limits how much very large values dominate fitting. Event heads learn from binary heavy-rain labels without multiplying the positive class weights, so useful alert sensitivity is an empirical question. The reports give event counts, mean absolute error for heavy events, Brier score, probability of detection, false-alarm ratio and critical success index. The last three use the fixed operating threshold in `configs/models.yaml`. Per-year MAE is in the JSON report.

Heavy rain begins at 64.5 mm/day. The category display rounds to one decimal place and uses IMD's boundaries for heavy, very heavy and extremely heavy rain. Event probabilities use the continuous threshold. IMD's terminology describes station accumulations. This project uses the same amount for a district average, which can miss a local downpour. [IMD forecasting and warning SOP, table 1.5](https://mausam.imd.gov.in/imd_latest/contents/pdf/forecasting_sop.pdf#page=25)

## Files and runtime

- `models/registry.json` identifies the current run and the model to use for each region and lead.
- `models/runs/<run_id>/` saves the preprocessor, event distributions and fitted local model artifacts. The model loader expects trusted artifacts from this project.
- `reports/prediction/<run_id>/metrics.md` compares the selected forecasts and all candidates. The JSON and CSV provide the underlying values for each region and lead. A skill above zero means lower MAE than the named baseline.
- `PredictionEngine.forecast` consumes a single district's consecutive issue-day features and returns a typed forecast for each lead, including its interval and heavy-rain probability. Longer leads model historical relationships in the gridded observations. Use the skill tables to see where those relationships add value.
