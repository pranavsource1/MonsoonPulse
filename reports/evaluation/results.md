# Pilot evaluation results

Forecast registry **20261210T161232-1f47eaa2**. Held-out rainfall scores cover **2022–2025** in calendar months 6, 7, 8, 9.

| State | Lead (days) | Selection | MAE (mm/day) | RMSE (mm/day) | R² | 80% interval coverage | Heavy-rain POD |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Karnataka | 1 | LSTM | 4.310 | 8.787 | 0.544 | 78.4% | 0.727 |
| Karnataka | 7 | LSTM | 5.646 | 11.369 | 0.236 | 78.5% | 0.287 |
| Kerala | 1 | XGBoost | 8.154 | 14.491 | 0.438 | 73.1% | 0.488 |
| Kerala | 7 | Random forest | 11.036 | 19.137 | 0.020 | 18.9% | 0.019 |

POD is probability of detection among observed heavy-rain district-days. The full table includes false-alarm ratio, critical success index, Brier score, and year-specific MAE in JSON.
[Forecast metrics](../prediction/20261210T161232-1f47eaa2/metrics.md) · [Metric JSON](../prediction/20261210T161232-1f47eaa2/metrics.json) · [Data manifest](../../data/processed/20261210T160514-356e70e9/manifest.json)

## Phase detection

| Scope | Daily reference | Onset pairs | Onset MAE (days) |
| --- | --- | ---: | ---: |
| Karnataka | rule-derived labels | 0 of 0 | — |
| Kerala | hybrid labels: verified IMD dates anchor onset; other phases are rule derived | 4 of 4 | 9.50 |

Rule-derived labels share input and logic with the detector. Independently dated onset pairs provide a separate check on Kerala timing.
[Detection results](../detection/20261210T160849-a5b68099/metrics.md) · [Onset comparison CSV](../detection/20261210T160849-a5b68099/onset_comparison.csv)

## Advisory ablation

Compared the verified workflow, direct predictor and the tool-free language model on 3 IMD-confirmed cases.
[Case-by-case results](../ablation/summary.md)

## Figures

- Held-out daily rainfall MAE by candidate model and lead. [PNG](rainfall_model_comparison.png) · [SVG](rainfall_model_comparison.svg)
- Skill versus baselines, empirical 80% interval coverage, and heavy-rain alert scores for the validation-selected models. [PNG](rainfall_skill_coverage_alerts.png) · [SVG](rainfall_skill_coverage_alerts.svg)
- Hybrid phase counts against the archived labels. [PNG](phase_confusion.png) · [SVG](phase_confusion.svg)
- Signed Kerala onset error against IMD dates. [PNG](kerala_onset_timing.png) · [SVG](kerala_onset_timing.svg)
- Median wall-clock latency on archived cases. [PNG](ablation_latency.png) · [SVG](ablation_latency.svg)
