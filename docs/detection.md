# Monsoon phase detection

Run `python -m monsoon detect` with the project environment from the repository root after preparing the IMD cache. The default regions are Karnataka and Kerala. The onset calculation reads grid cells directly, while the Phase 1 tables remain the district forecasting inputs. Select another scope with `--regions Karnataka karnataka/mysuru`, `--regions all` for all available states, or `--regions india` for the country. State and district coverage follows the configured boundary edition.

The run writes its model, evaluation and daily decisions to `reports/detection/<run_id>/`. Run the notebook using the same environment:

```powershell
.\.venv\Scripts\python.exe scripts/run_detection_notebook.py reports/detection/<run_id>
```

Open [the notebook source](../notebooks/monsoon_detection.ipynb) to work interactively. It uses the latest run by default. Set the `MONSOON_DETECTION_RUN` environment variable to select a different run.

## Detection logic

- **Onset** uses the proportion of grid centers that recorded at least 2.5 mm on both yesterday and today. Only centers observed on both days enter the denominator, subject to a coverage check. The method adapts IMD's station criteria to grid centers in the selected boundary. It uses no rainfall after the date of assessment. [IMD operational onset criteria](https://mausam.imd.gov.in/responsive/monsooninformation_onset.php)
- **Active and break** use the cosine-weighted daily rainfall anomaly. The mean and standard deviation use neighboring dates around the calendar day in training years only. The rules require three continuous threshold exceedances and confirm the spell on the third day. The national run uses the intersection of Indian land in the boundary layer with an approximate Core Monsoon Zone box. The project applies the spell thresholds within June–September for local regions. [IMD active and break monitoring](https://imdpune.gov.in/seasons/zone.html)
- **Withdrawal** uses a series of low-rainfall days after the configured date. Karnataka and Kerala use an October gate. The result is a rainfall proxy. The official southern withdrawal also considers circulation changes. [IMD withdrawal criteria](https://mausam.imd.gov.in/responsive/monsooninformation_withdrawal.php)

The default mode is `RAINFALL_ONLY`. Optional onset mode uses a local file with the fields `region,date,wind_top_hpa,u850_knots,olr_w_m2`. Enable `full_criteria.enabled` and pass `--atmosphere` to apply it. Supply the top pressure of a contiguous westerly layer, the 850 hPa zonal wind in knots, and OLR in W/m² for the appropriate onset domains. The wind top cannot be inferred from a pair of 850 and 200 hPa values. A date with all three inputs uses `FULL_CRITERIA` during onset assessment. A date with incomplete inputs uses `RAINFALL_ONLY` with a caveat. The pilot evaluation is rainfall-only. The optional CSV is an interface for atmospheric observations.

The Random Forest uses calendar position, observed rainfall, recent totals, two-day wet fraction and standardized anomaly. It fits each region separately with class weights and a fixed seed. During training, an official onset date anchors the onset label and separates the pre-onset period when a reference is available. The other phases use the rule labels. At runtime, the rules confirm the phase. A strong model disagreement lowers the displayed confidence and is logged for the Verifier. When a spell has one day left to reach the rule threshold, the model can issue an early watch. The confidence score is a heuristic and the forest probability is an uncalibrated vote.

## Run outputs

| File | Contents |
| --- | --- |
| `phases.parquet` | Daily rule phase, hybrid decision, classifier vote, optional watch, criteria, caveats, detection mode and days since onset. Criteria and caveats use JSON strings. `target_phase` is for evaluation. |
| `phase_oof.parquet` | Phase and days since onset for rainfall model training. Each season is generated with a climatology and classifier fitted through the preceding year. The initial warm-up years have no out-of-fold rows. |
| `detection_models.joblib` | Fitted classifier and climatology for each region. Load this file only from a locally generated run. |
| `metrics.json` and `metrics.md` | Test-year classifier agreement, F1 by phase, reference coverage and onset timing error. The JSON also records provenance and the confusion matrices. |
| `onset_comparison.csv` | Detected and verified onset date by region and year, signed timing error where available, and source URLs. |

Use `phase_oof.parquet` for training features. For validation and testing, select the corresponding rows in `phases.parquet` and use `phase` and `days_since_onset`. Exclude `target_phase`. When tuning within the training period, refit the data and detection preprocessing at the fold cutoff. Leave warm-up rows without a phase input, or exclude them in the experiment.

Only Kerala has verified statewide onset dates in the supplied reference table. Daily phase F1 mostly measures agreement with heuristic labels. Use the independent Kerala onset comparison to examine date accuracy. The state polygons and the gridded product differ from IMD's station sample. The detector's dates are estimates for this project.
