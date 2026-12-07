# Data dictionary

| File | Contents |
| --- | --- |
| `district_daily.parquet` | One row per district and calendar day with observed district rainfall in mm/day and available temperatures in degrees Celsius. Each variable has counts for selected, valid and flagged cells. |
| `features.parquet` | Issue-date features with chronological split and season flags. Includes rainfall lags, rolling totals and maxima, district climatology and anomalies, shared-border neighbor rainfall, and dry-spell length. |
| `climatology.parquet` | Mean observed rainfall or temperature by district and calendar month/day from the training years. A day with no training values has no climatology estimate. |
| `scaler.json` | Training means and population standard deviations by numeric feature. Constant columns use scale one. Apply `(value - mean) / scale` at model time. |
| `manifest.json` | Date range, effective split, source, variables, region scope, input hashes, run hash, aliases and input warnings. |
| `quality.md` and `quality.json` | Missing daily counts and percentages before interpolation, flagged cell-days and selected cell counts per district, year and variable. |

Rainfall uses grid centers covered by the district polygon, weighted by the cosine of latitude. A grid center on an edge may contribute to both districts. Temperature uses the overlap between each district and the footprints of the coarser temperature cells, weighted by the cosine of latitude. A district day remains missing if the fraction of valid rainfall centers or the fraction of valid temperature overlap falls below the configured minimum. Negative rainfall is flagged and masked. High rainfall above the configured review threshold is flagged and retained. Temperature values outside the configured implementation bounds are flagged and masked. Neighbor features use districts with a shared polygon edge, including across state lines. Small gaps between boundary geometries can leave fewer neighbors.

Each row represents information available at the end of its issue day. A one-day forecast would target the following date. Rainfall lags exclude the issue day and rolling windows include it. A short interior gap is interpolated in the feature window once its next observation is available. Incomplete rolling windows stay missing. The observed target series stays unchanged. Dry-spell counts restart after a wet or missing day. Neighbor rainfall uses observed values on the issue date.

The default split trains through 2018, validates through 2021, and reserves later years for testing. For expanding-window model selection, refit the climatology and scaler at each fold's training cutoff. The climatology is based on calendar month and day so leap years do not shift the summer reference days. The full daily series preserves antecedent conditions and adds flags for the June–September monsoon and the wider mid-May through November detection window.

The Phase 2 detector supplies phase and days since onset. The [detection guide](detection.md) describes how to join its chronological outputs to district forecasting features.
