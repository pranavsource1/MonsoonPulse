# An Agentic AI Framework for Monsoon Detection, Rainfall Prediction and Weather-Based Decision Support

An end-to-end, verifier-gated agentic AI framework for southwest monsoon phase detection, 1–7 day district-level rainfall forecasting with uncertainty intervals (10th / 50th / 90th percentiles), and persona-specific decision support across India, with a validated pilot on **Karnataka** and **Kerala**.

> **Disclaimer:** Research and educational decision-support prototype only; not an official forecast. Always follow official India Meteorological Department (IMD) warnings and bulletins.

---

## 5-Minute Quickstart

For a prepared workspace, start `python -m monsoon serve` from the project environment and `npm.cmd run dev` from `frontend` in a second terminal. Open the dashboard and select **Live** for the latest completed day in India. **Historical demo** opens the August IMD replay. [Open Monsoon Atlas](http://127.0.0.1:5173/) · [Four-minute demo](docs/demo.md)

Use Python 3.12 (and Node.js 22.19+ for the frontend). On Windows PowerShell from the repository root:

```powershell
.\setup.ps1
.\.venv\Scripts\python.exe -m monsoon data --download
.\.venv\Scripts\python.exe -m monsoon detect
.\.venv\Scripts\python.exe -m monsoon train
.\.venv\Scripts\python.exe -m monsoon evaluate
.\.venv\Scripts\python.exe -m monsoon kb build
.\.venv\Scripts\python.exe -m monsoon serve
```

With GNU Make:

```sh
make setup PYTHON=python3.12
make data && make detect && make train && make evaluate && make kb && make serve
```

In a second terminal, start the **Monsoon Atlas** frontend:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [Monsoon Atlas](http://127.0.0.1:5173/) or Swagger API docs at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### Notes on Data, Other States, and Offline Demo
- **Boundaries & Manual IMD Fallback:** A fresh checkout needs `data/reference/districts.geojson`. See [data/README.md](data/README.md) for preparing DataMeet boundaries and dropping annual IMD `.GRD`/NetCDF files if downloads fail.
- **Additional States:** To run outside Karnataka and Kerala, pass `--states all` or a space-separated state list to `monsoon data` and `monsoon train`.
- **Offline / Demo Mode:** Run `make demo` (or `.\.venv\Scripts\python.exe -m monsoon schedule --once --date 2021-08-01` then `serve`) and keep `DEMO_MODE` enabled in the UI; a visible banner indicates archived/demo data.
- **Docker Compose:** See [docs/docker.md](docs/docker.md) to run the prepared backend and nginx-proxied frontend via `docker compose up --build`.

---

## Architecture Overview

The system combines a leakage-safe chronological data/ML pipeline with a stateful **LangGraph** workflow (`src/monsoon/agents/graph.py`):

1. **Orchestrator (`src/monsoon/agents/routing.py`):** Resolves region, date, and intent directly for structured API/UI calls (no LLM needed) or via a rule-based/LLM parser for free-text chat.
2. **Data Agent:** Loads cached IMD gridded rainfall (`0.25° × 0.25°`) and temperature (`1° × 1°`), optional Open-Meteo provisional observations, and computes `39` leakage-safe district features.
3. **Detection Agent:** Runs hybrid rule-based + Random Forest phase detection (`pre_onset`, `onset`, `active`, `break`, `normal`, `withdrawal`) and explicitly tags `RAINFALL_ONLY` vs `FULL_CRITERIA` mode.
4. **Prediction Agent:** Loads the validation-frozen `models/registry.json` (`20261206T172841-5f3af3b0`) to produce 1–7 day `(low, median, high)` quantile forecasts and heavy-rain (`≥ 64.5 mm/day`) exceedance probabilities.
5. **Decision Support Agent:** Retrieves chunks from `knowledge_base/` (`sentence-transformers/all-MiniLM-L6-v2`) and composes persona-tailored advisories (`farmer`, `municipal_officer`, `reservoir_operator`, `student_researcher`) via an optional LLM or deterministic template fallback.
6. **Verifier & Audit Log:** Checks conflict rules, staleness, interval width, and numeric/citation guards (`src/monsoon/rag/guards.py`), triggers at most one retry on failure, falls back cautiously when unresolved, and persists every trace to SQLite and JSONL (`GET /api/v1/runs/{run_id}`).

See [docs/architecture.md](docs/architecture.md) for system, agent graph, data flow, and sequence Mermaid diagrams.

---

## Screenshots

- `[PLACEHOLDER: Replace with Dashboard screenshot showing Karnataka/Kerala monsoon status card, 7-day forecast chart, and district alert map]`
- `[PLACEHOLDER: Replace with "Why this advice?" drawer and Weather Chat streaming screenshot]`
- `[PLACEHOLDER: Replace with Model & Evaluation page screenshot]`

---

## Results Summary

*All figures below are generated from the pilot evaluation on held-out years **2022–2025** (June–September rainfall; May–November phase detection) using registry `20261206T172841-5f3af3b0`.*

### Held-Out Rainfall Forecast (Selected Models)

| State | Lead (days) | Selection | MAE (mm/day) | RMSE (mm/day) | R² | 80% Interval Coverage | Heavy-Rain POD |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Karnataka | 1 | LSTM | 4.352 | 9.012 | 0.520 | 77.5% | 0.467 |
| Karnataka | 7 | LSTM | 5.591 | 11.407 | 0.231 | 77.4% | 0.000 |
| Kerala | 1 | XGBoost | 8.330 | 14.934 | 0.403 | 74.0% | 0.474 |
| Kerala | 7 | Random Forest | 11.036 | 19.137 | 0.020 | 18.9% | 0.019 |

### Phase Detection (`RAINFALL_ONLY` Mode)

| State | Classifier/Rule Agreement | Independent IMD Onset Pairs | Onset MAE (days) |
| --- | ---: | ---: | ---: |
| Karnataka | 0.76 | 0 / 0 | — |
| Kerala | 0.82 | 4 / 4 | 9.50 |

### Historical Event Ablation (3 IMD-Confirmed Kerala Cases)

| Variant | Cases | Numeric Faithfulness | Citations | Internal Consistency | Median Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full agentic pipeline | 3 | 100.0% (228) | — | 100.0% (3) | 112.2 |
| Standalone predictor | 3 | 100.0% (168) | — | 100.0% (3) | 35.1 |
| Single-prompt LLM (`SmolLM2-135M-Instruct`) | 3 | 41.2% (17) | — | 66.7% (3) | 7918.5 |

### Latency & Frontend Audit
- **API Latency ([reports/benchmark/api_latency.md](reports/benchmark/api_latency.md)):** Dashboard endpoints `2.5–7.0 ms` p95; `advisory` `106.6 ms` p95; `chat_first_token` SSE `91.3 ms` p95 (target `< 10,000 ms`).
- **Lighthouse ([reports/frontend/lighthouse.md](reports/frontend/lighthouse.md)):** Desktop `100` Performance / `100` Accessibility; Mobile `91` Performance / `100` Accessibility.

Full tables and publication figures are in [reports/evaluation/results.md](reports/evaluation/results.md) and [reports/ablation/summary.md](reports/ablation/summary.md).

---

## Limitations

1. **Gridded Data Resolution:** IMD `0.25° × 0.25°` (~25 km) district-averaged rainfall smooths localized convective extremes (as seen in the July 2024 Wayanad episode).
2. **Low Skill at Long Leads:** Forecast skill (`R²` and heavy-rain POD) decays sharply by lead days 5–7 when predicting solely from past gridded rainfall and temperature.
3. **Rainfall-Only Mode:** Default onset detection lacks 850/200 hPa wind and OLR criteria, causing pre-monsoon showers to trigger early onset (`9.50` days MAE in Kerala).
4. **Label Circularity:** Non-onset phase labels for the ML classifier are derived from the rule engine, bounding what the classifier adds beyond rules.
5. **Knowledge-base coverage.** The registered passages cover farm weather, flood preparedness and reservoir operations. Responses depend on the district, audience and available evidence. [Source register](knowledge_base/sources.yaml)
6. **Not an Official Forecast:** Intended strictly as an academic decision-support prototype.

---

## Checks & Documentation

Run backend tests and linters:

```powershell
.\.venv\Scripts\python.exe -m pytest --cov=monsoon --cov-report=term-missing
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m black --check src tests scripts
.\.venv\Scripts\python.exe -m mypy
```

Run frontend unit tests:

```powershell
Set-Location frontend
npm.cmd test
```

Key documentation:
- [Project Report Skeleton](docs/report_skeleton.md) · [Synopsis Traceability Matrix](docs/traceability.md) · [Viva Notes (30 Q&A)](docs/viva_notes.md)
- [Architecture](docs/architecture.md) · [Demo Script](docs/demo.md) · [Docker Guide](docs/docker.md) · [Evaluation Protocol](docs/evaluation.md)
- [Data Dictionary](docs/data_dictionary.md) · [Detection Guide](docs/detection.md) · [Forecasting Guide](docs/forecasting.md) · [Advisories Guide](docs/advisories.md) · [Agents Guide](docs/agents.md) · [API Guide](docs/api.md) · [Frontend Guide](docs/frontend.md)
