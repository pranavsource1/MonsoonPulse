# Project Report Skeleton

**Title:** An Agentic AI Framework for Monsoon Detection, Rainfall Prediction and Weather-Based Decision Support  
**Course:** `[PLACEHOLDER: Course Code / 3-Credit Mini Project]`  
**Author(s):** `[PLACEHOLDER: Student Name(s) and USN/Roll Number(s)]`  
**Faculty Guide:** `[PLACEHOLDER: Guide Name and Department]`  
**Institution:** `[PLACEHOLDER: Department, College Name, Academic Year]`

---

## Abstract

This project presents a modular, verifier-gated agentic AI framework for southwest monsoon phase detection, 1–7 day district-level rainfall forecasting with uncertainty intervals, and persona-specific weather decision support across India, with a validated pilot on **Karnataka** and **Kerala**. Using IMD Pune daily gridded rainfall (`0.25° × 0.25°`) and temperature (`1° × 1°`) from **2000–2025** under strict chronological splits (train `2000–2018`, validation `2019–2021`, test `2022–2025`), the forecasting pipeline compares Random Forest, XGBoost, and PyTorch LSTM models against climatology and persistence baselines. A LangGraph multi-agent workflow orchestrates data preparation, hybrid rule/ML monsoon detection (`RAINFALL_ONLY` default mode), quantile rainfall prediction, retrieval-augmented advisory composition, and a deterministic Verifier with numeric and citation guards. On the held-out 2022–2025 test set, the validation-selected models achieve lead-1 MAE of **4.352 mm/day** (Karnataka, LSTM, `R² = 0.520`) and **8.330 mm/day** (Kerala, XGBoost, `R² = 0.403`), while the full agentic pipeline achieves **100.0%** numeric faithfulness across **228** claims in historical ablation compared to **41.2%** for a tool-free single-prompt LLM, and serves dashboard APIs with p95 latency at or below **106.6 ms**.

---

## 1. Introduction

### 1.1 Background and Motivation
The southwest monsoon (June–September) drives agricultural planning, reservoir management, and urban flood preparedness across India. Translating raw meteorological grids into district-level, actionable, and trustworthy guidance requires combining quantitative forecasting with transparent phase detection and strict safeguards against hallucinated advice.

### 1.2 Problem Statement
Conventional weather portals expose raw numerical outputs without tailoring them to user roles (farmers, municipal officers, reservoir operators, researchers), while unconstrained Large Language Models (LLMs) risk fabricating rainfall figures or issuing internally inconsistent recommendations. There is a need for an open-data, reproducible, end-to-end framework that grounds every number in verified tool outputs and validates every advisory before presentation.

### 1.3 Scope and Pilot Region
- **Geographic Design Scope:** All of India at district level (`data/reference/districts.geojson`), extensible via `--states all` or state lists without code changes.
- **Validated Pilot:** **Karnataka** and **Kerala** (2000–2025).
- **Season & Horizon:** Southwest monsoon (JJAS) with pre-onset (May) and withdrawal (October–November) windows; 1–7 day daily rainfall forecasts with 10th/50th/90th percentile uncertainty intervals.
- **Disclaimer:** Decision-support prototype only; not an official forecast. Users must follow official India Meteorological Department (IMD) bulletins.

---

## 2. Literature Review

`[PLACEHOLDER: Insert your synopsis Literature Review subsections here, mapping directly to your synopsis references [1] through [20]. Do not add unverified citations.]`

| Reference | Topic / Focus | Relevance to This Framework |
| --- | --- | --- |
| `[1]`–`[5]` | `[PLACEHOLDER: Monsoon onset, active/break dynamics, IMD criteria]` | `[PLACEHOLDER]` |
| `[6]`–`[10]` | `[PLACEHOLDER: Statistical / ML / LSTM rainfall forecasting]` | `[PLACEHOLDER]` |
| `[11]`–`[15]` | `[PLACEHOLDER: Multi-agent AI, LangGraph, RAG grounding]` | `[PLACEHOLDER]` |
| `[16]`–`[20]` | `[PLACEHOLDER: Agromet & disaster decision support systems]` | `[PLACEHOLDER]` |

---

## 3. Objectives

The project satisfies the eight specific objectives defined in the synopsis (see [Traceability Matrix](traceability.md)):

1. Automate acquisition and preprocessing of IMD gridded rainfall/temperature and district-level spatial aggregation with data quality reporting.
2. Detect monsoon onset, active/break spells, normal phase, and withdrawal using a hybrid rule-and-classifier approach with explicit capability modes.
3. Develop and compare baseline (climatology, persistence) and ML/DL rainfall models (Random Forest, XGBoost, LSTM) with 10th–50th–90th percentile uncertainty intervals.
4. Orchestrate specialized agents (Orchestrator, Data, Detection, Prediction, Decision Support, Verifier) using a typed LangGraph state machine.
5. Generate grounded, explainable, persona-specific advisories using local RAG retrieval and deterministic numeric/citation guards.
6. Verify every output against consistency and safety rules and persist full audit traces in SQLite and JSONL.
7. Evaluate the system quantitatively and qualitatively, including an ablation study on IMD-confirmed historical events.
8. Deploy an interactive FastAPI backend and responsive, accessible React dashboard (`Monsoon Atlas`) with Docker support.

---

## 4. Methodology

### 4.1 Data Layer and Leakage-Safe Preprocessing
- **Primary Source:** IMD Pune daily gridded rainfall (`0.25° × 0.25°`) and temperature (`1° × 1°`, Tmax/Tmin) for `2000–2025`.
- **Optional Adapters:** Open-Meteo (provisional live/recent observations), ERA5 / NOAA OLR (atmospheric criteria).
- **Spatial Aggregation:** Grid-to-district aggregation using open district boundaries (`configs/data.yaml`), requiring at least `50%` valid grid cells (`min_grid_fraction: 0.5`).
- **Quality Control:** IMD fill values (`-999.0`, `-9999.0`, `99.9`) converted to `NaN`; short gaps up to `2` days interpolated; physical bounds flag negative or `> 1000.0 mm/day` values rather than silently dropping extremes.
- **Chronological Split:** Train `2000–2018`, Validation `2019–2021`, Test `2022–2025`. Normalizers, climatology, and anomaly standard deviations are fit on the training period only.
- **Feature Engineering:** `39` leakage-safe district-day features including 1–7 day lags, 3/7/15-day rolling totals/maxima, cyclical day-of-year encodings, anomalies, dry-spell counters, neighbouring-district spatial means, and out-of-fold detected monsoon phases.

### 4.2 Hybrid Monsoon Phase Detection
- **Capability Modes:** Explicitly reports `RAINFALL_ONLY` (default when only IMD rainfall/temperature is present) vs `FULL_CRITERIA` (when wind/OLR adapters are enabled).
- **Rule Engine (`configs/detection.yaml`):**
  - *Onset:* From `05-11`, ≥ `2.5 mm/day` across ≥ `60%` of cells (`min_grid_coverage: 0.70`) for 2 consecutive days.
  - *Active / Break:* Standardized rainfall anomaly `z ≥ +1.0` (active) or `z ≤ -1.0` (break) for ≥ `3` consecutive days during `06-01` to `09-30`.
  - *Withdrawal:* Rainfall `< 2.5 mm/day` for `5` consecutive days after `09-15` (`10-02` override for Karnataka/Kerala).
- **ML Classifier:** Random Forest (`80` trees, `max_depth: 10`) trained on rule-derived labels plus verified IMD Kerala onset dates (`data/reference/onset_dates.csv`), combined with rules via documented precedence and disagreement confidence penalties.

### 4.3 Multi-Horizon Quantile Rainfall Prediction
- **Baselines:** Training-period day-of-year climatology and persistence (last observed day).
- **Models:** Random Forest (empirical tree quantiles), XGBoost (`reg:quantileerror`), and PyTorch LSTM (`sequence_days: 10`, pinball-loss heads) trained directly for leads 1–7.
- **Model Selection:** Hyperparameters tuned via expanding-window CV (`2015–2018`) on training data; best model per state and lead frozen in `models/registry.json` using **validation MAE (`2019–2021`)** only.
- **Heavy-Rain Alerts:** IMD threshold (`≥ 64.5 mm/day`), with alert trigger probability `≥ 0.20` (`configs/models.yaml`).

### 4.4 Agentic Architecture, RAG, and Verification
- **LangGraph Workflow:** `Orchestrator -> Data -> Detection -> Prediction -> Decision Support -> Verifier`, with bounded single-retry edges and a cautious fallback (`docs/architecture.md`).
- **Knowledge Base & Guards:** Local embeddings (`sentence-transformers/all-MiniLM-L6-v2`, `top_k: 5`, `min_similarity: 0.35`). Retrieved chunks are treated as untrusted data. Number and citation guards (`src/monsoon/rag/guards.py`) reject any ungrounded numeric claim or invalid chunk ID.
- **Verifier & Confidence:** Evaluates rule conflicts, phase disagreement, staleness (`stale_after_hours: 36`), interval width (`max_interval_ratio: 4.0`), and guard outcomes. Confidence combines freshness (`0.25`), skill (`0.25`), interval calibration (`0.20`), phase agreement (`0.20`), and retrieval (`0.10`).

---

## 5. Implementation

- **Backend:** Python 3.12, FastAPI (`/api/v1`), Pydantic v2, SQLite + JSONL audit store (`src/monsoon/api/`), APScheduler.
- **Frontend (`frontend/`):** Vite + React + TypeScript + Tailwind CSS, `react-leaflet` choropleth map, Recharts forecast bands, TanStack Query, `DEMO_MODE` banner, and **"Why this advice?"** audit drawer.
- **Packaging & CI:** `Makefile`, `setup.ps1`, `Dockerfile.backend`, `Dockerfile.frontend`, `docker-compose.yml`, GitHub Actions (`ruff`, `black`, `mypy`, `pytest`, Vitest).

`[PLACEHOLDER: Insert Dashboard, Chat, and Evaluation UI screenshots here after capturing from the running application.]`

---

## 6. Results and Analysis

*All metrics below are taken directly from generated artifacts under `reports/` (Registry `20261206T172841-5f3af3b0`, Data Run `20261206T164823-0e77f840`).*

### 6.1 Held-Out Rainfall Prediction (2022–2025, JJAS)

From `reports/prediction/20261206T172841-5f3af3b0/metrics.md`:

| State | Lead (days) | Selected Model | MAE (mm/day) | Skill vs Climatology | Skill vs Persistence | 80% Interval Coverage | Heavy-Rain POD |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Karnataka | 1 | LSTM | 4.352 | 0.300 | 0.175 | 77.5% | 0.467 |
| Karnataka | 2 | LSTM | 4.929 | 0.207 | 0.209 | 77.9% | 0.087 |
| Karnataka | 3 | LSTM | 5.240 | 0.157 | 0.223 | 79.4% | 0.027 |
| Karnataka | 4 | LSTM | 5.414 | 0.129 | 0.246 | 78.0% | 0.007 |
| Karnataka | 5 | LSTM | 5.491 | 0.117 | 0.266 | 74.7% | 0.000 |
| Karnataka | 6 | LSTM | 5.563 | 0.105 | 0.285 | 74.5% | 0.007 |
| Karnataka | 7 | LSTM | 5.591 | 0.101 | 0.292 | 77.4% | 0.000 |
| Kerala | 1 | XGBoost | 8.330 | 0.311 | 0.152 | 74.0% | 0.474 |
| Kerala | 2 | Random Forest | 9.740 | 0.194 | 0.192 | 21.0% | 0.225 |
| Kerala | 3 | Random Forest | 10.420 | 0.138 | 0.236 | 20.0% | 0.115 |
| Kerala | 4 | Random Forest | 10.694 | 0.116 | 0.259 | 19.8% | 0.062 |
| Kerala | 5 | Random Forest | 10.870 | 0.101 | 0.281 | 20.1% | 0.024 |
| Kerala | 6 | Random Forest | 10.990 | 0.091 | 0.309 | 20.0% | 0.014 |
| Kerala | 7 | Random Forest | 11.036 | 0.087 | 0.323 | 18.9% | 0.019 |

- **Key Findings:**
  - All selected models outperform both climatology and persistence baselines on MAE across leads 1–7.
  - Forecast skill decays with lead time: `R²` drops from `0.520` (lead 1) to `0.231` (lead 7) in Karnataka, and from `0.403` (lead 1) to `0.020` (lead 7) in Kerala. Heavy-rain POD drops from `0.467`–`0.474` at lead 1 to `0.000`–`0.019` by lead 7.
  - **Calibration Finding:** In Kerala leads 2–7, validation-MAE selection picked Random Forest, which exhibited narrow intervals (`18.9%`–`21.0%` coverage vs `80%` target), whereas XGBoost (`71.5%`–`74.0%`) and LSTM (`72.0%`–`75.2%`) maintained well-calibrated intervals.
- **Figures:** See `reports/evaluation/rainfall_model_comparison.png` and `reports/evaluation/rainfall_skill_coverage_alerts.png`.

### 6.2 Monsoon Phase Detection (2022–2025, May–Nov)

From `reports/detection/20261206T171307-178c36c9/metrics.md` and `reports/evaluation/results.md`:

| State | Mode | Classifier/Rule Agreement | Independent Onset Pairs | Onset MAE (days) |
| --- | --- | ---: | ---: | ---: |
| Karnataka | `RAINFALL_ONLY` | 0.76 | 0 / 0 | — |
| Kerala | `RAINFALL_ONLY` | 0.82 | 4 / 4 | 9.50 |

- **Figures:** See `reports/evaluation/phase_confusion.png` and `reports/evaluation/kerala_onset_timing.png`.

### 6.3 Advisory Ablation on Historical Events

From `reports/ablation/summary.md` (3 IMD-confirmed Kerala cases: `kerala-onset-2024`, `kerala-onset-2025`, `wayanad-heavy-rain-2024`):

| Variant | Cases | Numeric Faithfulness | Citations | Internal Consistency | Manual Actionability | Median Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Full agentic pipeline | 3 | 100.0% (228) | — | 100.0% (3) | `[PLACEHOLDER]` | 112.2 |
| Standalone predictor | 3 | 100.0% (168) | — | 100.0% (3) | `[PLACEHOLDER]` | 35.1 |
| Single-prompt LLM (`SmolLM2-135M-Instruct`) | 3 | 41.2% (17) | — | 66.7% (3) | `[PLACEHOLDER]` | 7918.5 |

- **Failure Analysis:**
  - On `wayanad-heavy-rain-2024` (issued `2024-07-28`, target `2024-07-30`), the archived lead-2 median was `5.4 mm` with `0.7%` heavy-rain probability against `96.7 mm` observed district-average gridded rainfall. The Verifier correctly approved the low-probability advisory with caveats, illustrating that verification ensures provenance rather than recovering missing synoptic predictors.
  - The tool-free LLM confused issue/target dates and expressed heavy-rain risk in millimetres rather than probabilities.
- **Figure:** See `reports/evaluation/ablation_latency.png`.

### 6.4 System Latency and Frontend Audit

- **API Latency (`reports/benchmark/api_latency.md`):** Dashboard endpoints (`regions`, `status`, `forecast`, `alerts`, `audit`, `models`, `evaluation`) achieved **2.5 ms – 7.0 ms p95**; `advisory` achieved **106.6 ms p95**; `chat_first_token` SSE achieved **91.3 ms p95** (well below the 10,000 ms requirement).
- **Lighthouse (`reports/frontend/lighthouse.md`):** Desktop **100** Performance / **100** Accessibility / **96** Best Practices / **91** SEO (`LCP 210 ms`, `CLS 0.011`); Mobile **91** Performance / **100** Accessibility / **96** Best Practices / **91** SEO (`LCP 2049 ms`, `CLS 0`).

---

## 7. Conclusion and Future Work

### 7.1 Conclusion
The framework demonstrates that combining chronological ML forecasting with a LangGraph multi-agent workflow, deterministic tool execution, and Verifier guards eliminates numeric hallucination (100.0% faithfulness vs 41.2% for a tool-free LLM) while meeting sub-second latency targets.

### 7.2 Limitations
1. **Gridded Resolution (`0.25°`):** District-averaged gridded rainfall smooths localized convective extremes.
2. **Long-Lead Skill Decay:** Skill and heavy-rain POD approach zero at leads 5–7 when relying solely on past gridded rainfall/temperature.
3. **Rainfall-Only Mode:** Default onset detection lacks 850/200 hPa wind and OLR criteria, leading to early pre-monsoon triggers (`9.50` days MAE in Kerala).
4. **Label Circularity:** Classifier training labels for active/break/normal phases are rule-derived.
5. **Knowledge-Base Coverage:** Ships with `TEMPLATE_` documents until verified public bulletins are ingested.
6. **Operational Disclaimer:** Research/educational prototype only; not an official IMD forecast.

### 7.3 Future Work
- Enable `FULL_CRITERIA` mode with ERA5 winds and NOAA OLR.
- Incorporate open NWP forecast covariates (e.g., GFS) for leads 3–7.
- Use calibration-aware composite model selection (MAE + interval coverage).
- Populate `knowledge_base/` with verified state agromet and NDMA documents.

---

## 8. References

`[PLACEHOLDER: Paste the exact references [1] to [20] from your approved synopsis here, plus the verified IMD and dataset URLs from data/README.md and data/reference/onset_dates.csv.]`
