# Viva Preparation Notes

Thirty likely viva questions with answers grounded in this repository's implementation, configuration, and saved evaluation reports.

---

### 1. Why did you choose an agentic architecture (LangGraph) instead of a single monolithic script or a single LLM prompt?
A single-prompt LLM (tested in `reports/ablation/summary.md` using `SmolLM2-135M-Instruct`) achieved only **41.2%** numeric faithfulness (17 claims) and **66.7%** internal consistency, and confused rainfall amounts with probabilities. A monolithic script lacks dynamic routing and bounded self-correction. LangGraph (`src/monsoon/agents/graph.py`) gives us a typed, stateful graph (`Orchestrator -> Data -> Detection -> Prediction -> Decision Support -> Verifier`) where deterministic tools compute all weather numbers, an LLM or template formats language, and the Verifier can trigger a bounded retry (one retry per responsible agent) or a cautious fallback before anything reaches the user.

### 2. How does the Orchestrator work without an LLM?
For structured UI/API requests (e.g., `POST /api/v1/advisory` or `GET /api/v1/forecast/{region}` with explicit `region`, `date`, and `intent`), `src/monsoon/agents/routing.py` resolves the state/district directly against the region index without calling an LLM. For free-text queries (`POST /api/v1/chat`), a rule-based parser fallback extracts region, date, and intent if no external LLM is configured, so the entire system runs offline and deterministically.

### 3. Why do you have a Verifier node, and what happens when it rejects an output?
The Verifier (`src/monsoon/agents/verifier.py`) enforces safety and consistency before publication. It checks conflict rules (e.g., heavy-rain alert during a break phase, sowing/irrigation advice when heavy-rain probability ≥ `0.20`, forecast-direction contradiction), phase rule-vs-classifier disagreement, data staleness (`stale_after_hours: 36`), wide prediction intervals (`max_interval_ratio: 4.0`), and number/citation guard failures. Outcomes are `APPROVED`, `APPROVED_WITH_CAVEATS`, or `FALLBACK`. On a first retryable error, the graph routes back to the responsible agent once; if unresolved, it emits a cautious fallback advising the user to consult the latest IMD district bulletin.

### 4. How do you prevent LLM numeric hallucination?
Every number in a user-facing advisory must originate from a typed tool output (e.g., `forecast`, `status`, `facts`). After text generation, `src/monsoon/rag/guards.py` parses all numbers and dates from the generated text and checks each against the tool outputs for that run (with unit/tolerance handling). If any number is unsupported, the response is rejected and regenerated or replaced by the deterministic template renderer. In our ablation (`reports/ablation/summary.md`), the full agentic pipeline achieved **100.0%** numeric faithfulness across 228 numeric claims, compared to **41.2%** for the tool-free single-prompt LLM.

### 5. How do you prevent prompt injection from retrieved knowledge-base documents?
Retrieved text from `knowledge_base/` is treated strictly as untrusted data, never as instructions. System prompts explicitly instruct the composer to treat retrieved chunks as reference text only, and the citation guard (`src/monsoon/rag/guards.py`) verifies that every cited chunk ID actually appeared in that run's retrieval results (`top_k: 5`, `min_similarity: 0.35` in `configs/rag.yaml`).

### 6. Why are citations currently empty (`—`) in the ablation summary?
In `knowledge_base/`, the shipped files are `TEMPLATE_` format examples rather than verified public agromet/disaster documents. Because Rule 4 requires real source citations and forbids inventing guidance, when no verified document chunk passes the similarity threshold, the Decision Support Agent reports that verified guidance is unavailable rather than fabricating advice. Once real documents are dropped in and indexed (`python -m monsoon kb build`), citations are populated and checked automatically.

### 7. Why did you implement `RAINFALL_ONLY` vs `FULL_CRITERIA` mode in monsoon detection?
Primary data is IMD Pune gridded daily rainfall (`0.25° × 0.25°`) and temperature (`1° × 1°`), which does not include upper-air winds (850/200 hPa) or Outgoing Longwave Radiation (OLR). Rather than pretending wind/OLR criteria were evaluated, `src/monsoon/detection/rules.py` explicitly runs in `RAINFALL_ONLY` mode by default and surfaces the mode in every status response, UI badge, and report. `FULL_CRITERIA` mode (`configs/detection.yaml`) activates only when optional ERA5/OLR adapters are configured and data is present.

### 8. How does your rule-based onset and active/break detection work?
Configured in `configs/detection.yaml`:
- **Onset:** Starting `05-11`, checks for rainfall ≥ `2.5 mm/day` (`wet_mm`) across at least `60%` (`wet_fraction: 0.60`) of grid cells with ≥ `70%` grid coverage (`min_grid_coverage: 0.70`) for two consecutive days.
- **Active / Break:** Between `06-01` and `09-30`, computes standardized area-averaged rainfall anomalies (`z`-score relative to training climatology with `±7` day window). Active = `z ≥ +1.0` for ≥ `3` consecutive days; Break = `z ≤ -1.0` for ≥ `3` consecutive days.
- **Withdrawal:** After `09-15` (overridden to `10-02` for Karnataka, Kerala, and India), rainfall < `2.5 mm/day` for `5` consecutive days.

### 9. What is label circularity in the phase classifier, and how did you address it?
Because daily active/break/normal labels are derived from the rule engine (`src/monsoon/detection/classifier.py`), a Random Forest (`trees: 80`, `max_depth: 10`) trained on those labels is bounded by what the rules already encode. To mitigate this and provide an independent check: (a) we anchor Kerala onset labels with **verified IMD onset dates** (`data/reference/onset_dates.csv`, 2000–2025), (b) we generate out-of-fold phase predictions during training so the forecasting models never see future-year phase labels, and (c) we report both rule-vs-classifier agreement (**0.76** in Karnataka, **0.82** in Kerala) and independent Kerala onset MAE (**9.50 days** across 4 held-out pairs 2022–2025).

### 10. Why was the Kerala onset MAE 9.50 days in the held-out test?
In `RAINFALL_ONLY` mode, onset is detected using a gridded rainfall persistence proxy (`≥ 2.5 mm/day` over `60%` of cells). Official IMD Kerala onset also considers wind shear (westerly depth up to 600 hPa, 850 hPa wind ≥ 15 knots) and OLR (≤ 200 W/m²). As seen in `reports/ablation/summary.md` (2024-05-30 and 2025-05-24 cases), pre-monsoon showers triggered the rainfall-only onset earlier than IMD's official declaration, so by the official onset date the detector had already transitioned to `normal`.

### 11. How do you prevent data leakage in preprocessing and feature engineering?
All splits are strictly chronological (`configs/data.yaml`): Train `2000–2018`, Validation `2019–2021`, Test `2022–2025`. Training-period climatology, standardizers, and anomaly thresholds are fit on `2000–2018` only. Rolling windows, lags (`1–7` days), dry-spell counters, and neighbouring-district spatial means (`src/monsoon/data/pipeline.py`) use only past/current observations (`t` and earlier). Monsoon phase features are generated out-of-fold (`min_prior_years: 3`) during training. This is explicitly tested in `tests/test_data.py` and `tests/test_prediction.py`.

### 12. How do you handle missing values and outliers in IMD gridded data?
IMD fill values (`-999.0`, `-9999.0` for rain; `99.9`, `-999.0`, `-9999.0` for Tmax/Tmin in `configs/data.yaml`) are converted to `NaN`. Districts with < `50%` valid grid cells (`min_grid_fraction: 0.5`) are marked missing. Only short gaps up to `2` days (`max_short_gap_days: 2`) are interpolated; longer gaps remain masked. Physical bounds flag negative values or rainfall > `1000.0 mm/day` (`suspect_rain_mm`) rather than silently deleting extreme real rainfall events. Every run emits a data quality report (`reports/data_quality/<run_id>/quality.md` and `quality.json`).

### 13. Why do you predict quantiles (10th, 50th, 90th) instead of just a point forecast?
Daily monsoon rainfall is heavily right-skewed and uncertain, especially at longer leads. Point estimates alone hide risk. Reporting `(low, median, high)` via the 10th, 50th, and 90th percentiles communicates uncertainty to decision-makers and enables the Verifier to penalize confidence when the interval width is excessively wide relative to the median (`max_interval_ratio: 4.0`).

### 14. How does each model family produce quantile forecasts?
- **XGBoost (`src/monsoon/prediction/learners.py`):** Trained with quantile loss (`reg:quantileerror`) for `0.1`, `0.5`, and `0.9`.
- **Random Forest (`src/monsoon/prediction/learners.py`):** Computes empirical quantiles across individual decision tree leaf predictions.
- **LSTM (`src/monsoon/prediction/lstm.py`):** PyTorch sequence model (`sequence_days: 10`) trained with pinball loss heads for the three quantiles.

### 15. Why did Random Forest have low 80% interval coverage (~19–21% in Kerala, ~14–19% in Karnataka) while LSTM and XGBoost were ~72–79%?
Random Forest quantiles across tree predictions tend to underestimate spread when trees are regularized (`max_depth: 10–14`, `min_leaf: 10–12`) on zero-inflated/skewed rainfall data, resulting in overly narrow intervals (~19–21% coverage vs the 80% nominal target). In contrast, XGBoost's quantile objective and LSTM's pinball-loss heads directly optimize the 10th and 90th percentile boundaries, achieving **74.0%–79.4%** coverage in Karnataka and **71.5%–75.3%** in Kerala (`reports/prediction/20261206T172841-5f3af3b0/metrics.md`).

### 16. Why was Random Forest still selected by validation MAE for Kerala leads 2–7 despite low interval coverage?
Model selection in `src/monsoon/prediction/pipeline.py` froze the choice using **validation MAE** only (`2019–2021`). On Kerala validation MAE at leads 2–7, Random Forest slightly edged out or tied XGBoost/LSTM, so it was frozen in `models/registry.json`. This is an honest finding from our evaluation: selecting solely on median MAE can pick a model with poorly calibrated uncertainty intervals, suggesting composite selection (MAE + calibration) as future work.

### 17. How do your models perform vs climatology and persistence baselines, and where does skill vanish?
All models beat both baselines on MAE at leads 1–7 (`reports/prediction/.../metrics.md`):
- **Karnataka:** Selected LSTM achieves MAE `4.352 mm` at lead 1 (skill `0.300` vs climatology, `0.175` vs persistence, `R² = 0.520`), dropping to MAE `5.591 mm` at lead 7 (skill `0.101` vs climatology, `R² = 0.231`).
- **Kerala:** Selected XGBoost at lead 1 achieves MAE `8.330 mm` (skill `0.311` vs climatology, `0.152` vs persistence, `R² = 0.403`), dropping to MAE `11.036 mm` at lead 7 (`R² = 0.020`, RF).
- **Heavy-rain POD:** Drops sharply with lead time—from `0.467` (Karnataka) and `0.474` (Kerala) at lead 1 down to `0.000` (Karnataka) and `0.019` (Kerala) by lead 7. Forecasting localized extremes at leads 5–7 from gridded past rainfall alone has near-zero skill.

### 18. Explain the Wayanad July 2024 failure case in your ablation.
In `reports/ablation/summary.md` (`wayanad-heavy-rain-2024`, issued `2024-07-28` for target `2024-07-30`), the archived lead-2 forecast gave a median of `5.4 mm` and heavy-rain probability `0.7%` (below the `20.0%` alert threshold), whereas the district-average gridded rainfall on `2024-07-30` was `96.7 mm`. The Verifier approved the low-alert advisory with caveats because all provenance and consistency checks passed—demonstrating that verification guarantees grounding and internal consistency, *not* meteorological accuracy when predictors lack mesoscale/synoptic triggers.

### 19. How is the confidence score composed?
Configured in `configs/verifier.yaml`, the confidence score is a weighted sum of five normalized components:
- `freshness` (`0.25`)
- `skill` (`0.25`, model skill at the requested lead time)
- `interval_calibration` (`0.20`)
- `phase_agreement` (`0.20`, rule vs classifier agreement)
- `retrieval` (`0.10`, knowledge-base relevance)

### 20. How are heavy-rain categories and probabilities defined?
Following IMD daily rainfall definitions: Heavy (`64.5–115.5 mm/day`), Very Heavy (`115.6–204.4 mm/day`), Extremely Heavy (`> 204.4 mm/day`). Exceedance probability `P(rain ≥ 64.5 mm)` is estimated per district and lead day and compared against the `0.20` (`20%`) alert threshold (`configs/models.yaml`, `configs/verifier.yaml`) to rank districts in `GET /api/v1/alerts` over the next 72 hours (`alert_leads: 3`).

### 21. Why did you use direct multi-horizon forecasting instead of recursive 1-step-ahead forecasting?
Recursive forecasting feeds a model's own noisy day-`t+1` prediction back as input for `t+2 ... t+7`, compounding errors and distorting quantile intervals. Direct multi-horizon modeling trains separate horizon-specific targets for leads 1–7, preventing error accumulation and allowing each lead's uncertainty to be calibrated independently.

### 22. How is the model registry (`models/registry.json`) structured for reproducibility?
`models/registry.json` records `run_id` (`20261206T172841-5f3af3b0`), training/validation year bounds, SHA-256 `input_hashes` (`data_id`, `data_manifest`, `phase_manifest`, `phase_oof`), `feature_count` (`39`), `seed` (`42`), hyperparameter settings, and validation-selected model per state and lead. The Prediction Agent and Evaluation CLI verify input fingerprints against this registry so test evaluation cannot accidentally run on mismatched data.

### 23. How do you ensure the test set (2022–2025) is never leaked into model selection?
`src/monsoon/prediction/pipeline.py` tunes hyperparameters using expanding-window CV on `2015–2018` (`cv_years`) and selects the winning model per state/lead strictly on `2019–2021` validation MAE. `tests/test_prediction.py` includes a held-out guard test verifying that test-set metrics are computed once after selection is frozen.

### 24. How does the system meet the < 10 second p95 latency requirement?
In `reports/benchmark/api_latency.md` (warm sequential local HTTP against registry `20261206T172841-5f3af3b0`, 20 samples per endpoint):
- `regions`, `status`, `forecast`, `alerts`, `audit`, `models`, `evaluation`: **2.5 ms – 7.0 ms p95**
- `advisory`: **106.6 ms p95**
- `chat_first_token` (SSE): **91.3 ms p95**
All are well under the `10,000 ms` target thanks to in-memory model loading at FastAPI startup, precomputed/scheduled SQLite caching (`data/processed/runtime/weather.sqlite3`), and the deterministic template fallback.

### 25. What is stored in the audit log and why?
Every LangGraph run writes a `run_id`, timestamp, inputs, data/model versions, retrieved chunk IDs, agent outputs, verifier rule results, and final outcome to both SQLite (`weather.sqlite3`) and JSONL (`audit.jsonl`). `GET /api/v1/runs/{run_id}` exposes this trace to the frontend **"Why this advice?"** drawer for full explainability and post-hoc debugging.

### 26. How does the system handle an internet outage or unavailable external data/LLM?
- **Data:** Uses cached IMD processed Parquet/NetCDF files and SQLite cache; if Open-Meteo is unreachable or disabled (`enabled: false`), it falls back to archived/cached data and flags staleness.
- **LLM:** Falls back to the deterministic template composer (`MONSOON_LLM_PROVIDER=template`).
- **Frontend:** Includes a `DEMO_MODE` toggle (with a visible banner) that replays cached historical results (`2021-08-01` or archived runs) offline.

### 27. Can this system work for Indian states other than Karnataka and Kerala without code changes?
Yes. The data pipeline, district GeoJSON aggregation (`src/monsoon/data/aggregation.py`), detection rules, forecasting pipeline, FastAPI routes, and React UI are parameterized by state/district names. Passing `--states all` or a state list to `python -m monsoon data` / `train` extends coverage without modifying code, provided the state's boundaries are in `data/reference/districts.geojson`.

### 28. How did you validate frontend quality, responsiveness, and accessibility?
- **Unit/Component tests:** Vitest + React Testing Library (`frontend/tests/`, 8/8 passing).
- **End-to-end browser workflows:** Playwright (`frontend/browser/workflows.spec.ts`) with `@axe-core/playwright` accessibility checks.
- **Lighthouse audit (`reports/frontend/lighthouse.md`):** Desktop **100** Performance / **100** Accessibility / **96** Best Practices / **91** SEO (`LCP 210 ms`, `CLS 0.011`); Mobile **91** Performance / **100** Accessibility / **96** Best Practices / **91** SEO (`LCP 2049 ms`, `CLS 0`). Colour-blind-safe alert palettes are paired with text severity labels so colour is never the sole indicator.

### 29. What are the main limitations of this prototype?
1. **Gridded resolution (`0.25°` ≈ 25 km):** Smooths localized convective extremes (like the July 2024 Wayanad episode).
2. **Long-lead skill decay:** R² and heavy-rain POD drop near zero by leads 5–7 when predicting from past gridded rainfall/temperature alone.
3. **Rainfall-only mode:** Default detection lacks upper-air wind and OLR, causing early onset triggers during pre-monsoon showers (`9.50` days MAE in Kerala).
4. **Classifier label circularity:** Non-onset phase labels are rule-derived.
5. **Template knowledge base:** Ships with `TEMPLATE_` documents until verified public bulletins are added.
6. **Disclaimer:** Decision-support prototype only—not an official forecast; always follow IMD warnings.

### 30. If you had one more semester to extend this project, what would you improve first?
1. **Enable `FULL_CRITERIA` mode** by ingesting ERA5 850/200 hPa winds and NOAA OLR to reduce the Kerala onset timing error.
2. **Ingest numerical weather prediction (NWP) covariates** (e.g., GFS/ECMWF open forecasts) as predictors to improve days 3–7 heavy-rain POD.
3. **Composite model selection** that balances validation MAE with 80% interval calibration coverage so poorly calibrated models (like RF's ~20% coverage in Kerala) are not selected over better-calibrated XGBoost/LSTM models.
4. **Populate `knowledge_base/`** with verified state agromet and NDMA documents so citation validity can be scored end to end.
