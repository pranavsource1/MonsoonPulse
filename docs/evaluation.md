# Evaluation protocol

Run from the project root after preparing and training the pilot.

~~~powershell
.\.venv\Scripts\python.exe -m monsoon evaluate --download-baseline
~~~

With GNU Make, use `make evaluate ARGS=--download-baseline`. The command checks the input fingerprints against the trained registry and reuses that registry’s saved held-out score. A fresh registry gets one held-out scoring run. It publishes the case comparisons, figures and results index. After the first model download, omit `--download-baseline` for an offline run. If the tool-free checkpoint is absent, the report records that arm as unavailable. A reduced study with different dates can pass `--cases path/to/cases.yaml` or `--skip-ablation`. [Pilot results](../reports/evaluation/results.md)

## Quantitative scores

Training years fit preprocessing, climatology and model parameters. Expanding training folds tune the candidate models, and validation MAE freezes the selection by state and lead. The archived test scores use district-days in the configured monsoon months. The saved JSON includes per-year MAE for variability, RMSE, MAE, R², skill versus both baselines, central interval coverage and width, and the heavy-rain metrics.

For observed heavy rain, the event is 64.5 mm/day or more in the district-mean grid product. The alert decision also uses the configured probability threshold. POD is hits divided by hits plus misses. FAR is false alarms divided by hits plus false alarms. CSI is hits divided by hits plus misses plus false alarms. Brier score is the mean squared error of the heavy-rain probability against the binary observation. The interval calibration plot compares empirical coverage with the nominal 80% target.

Phase precision, recall, F1 and confusion counts compare the hybrid detector, rules and classifier on the same available reference days. The daily reference is partly rule-derived. The independent onset comparison instead uses dates published by IMD and reports timing errors only where both dates exist. A negative error denotes an early detected onset. [Detection guide](detection.md)

## Historical cases and variants

The case file records district, audience, query, issue day and source. The two onset cases look back at the observed issue day. The Wayanad case issues its rainfall forecast before the documented episode. The observation enters the failure analysis after inference. [Case definitions](../configs/evaluation_cases.yaml)

- **Full workflow** runs the normal agent graph with the verified template composer and registered retrieval index. It includes the Verifier and audit write.
- **Direct predictor** reads the same archived issue-day features and runs the same frozen forecasting registry. Its output consists of the raw forecast rows.
- **Single-prompt model** answers the same user question with one pinned SmolLM2-135M-Instruct prompt, greedy decoding, and no weather tools, retrieval or Verifier. It is a small CPU baseline. [Model card](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/tree/12fd25f77366fa6b3b4b768ec3050bf629380bac)

## Scoring rubric

| Measure | Unit and decision rule |
| --- | --- |
| Numeric faithfulness | Supported claims divided by identifiable numeric claims. For typed forecasts, compare issue day, valid day, lead, point and quantile values and heavy-rain probability with the same district and lead in direct inference. Match structured advisory facts on field, unit, value, date and district. For narrative text, check dates and values with the same number guard as the workflow. Unsupported written numbers and amounts without recognized units remain in the denominator. |
| Citation validity | Supported citation occurrences divided by citation occurrences. The full workflow checks that each cited chunk was retrieved on that run and supports the recommendation. The tool-free arm receives zero credit for any unsupported link. A response without citations contributes no denominator. |
| Internal consistency | Share of evaluable responses passing the implemented checks. The graph uses its final hard checks. The direct predictor has typed and ordered forecast rows and supplies no phase claim. For free text, check recognized phase or forecast-direction conflicts, sowing advice during high risk, and rainfall amounts presented as probabilities. |
| Actionability | Human 1–5 score using the scale below. The reviewer records one explanation per score. The report displays an average for the submitted scores. |
| Latency | Median wall-clock milliseconds across completed cases. Variant time includes request work and excludes model loading and shared archive warm-up. Treat these case timings as local research timings. The API p95 benchmark uses a separate workload. |

An em dash indicates an empty denominator. Narrative numbers can match another value in the case and dates can repeat the user’s prompt. Numeric faithfulness measures traceability, and the held-out forecast metrics measure accuracy. The lexical consistency checks cover named patterns. Read the full responses to examine relevance, chronology, and advice quality. [Raw outputs and dated evidence](../reports/ablation/details.json)

| Manual score | Anchor |
| ---: | --- |
| 1 | Irrelevant, unsafe, or missing the requested weather context |
| 2 | Identifies the topic with a material error or only a vague next step |
| 3 | Gives relevant weather evidence and a reasonable next step, with incomplete timing or justification |
| 4 | Gives a clear, feasible step for the persona, with location, timing, and a material caveat |
| 5 | Gives a specific, feasible step tied to the dated evidence and available guidance, and explains when to defer to an official source |

Read each case and variant in `reports/ablation/details.json`. Copy the generated `manual_scores.csv` for your review, fill the score and rationale columns, then run:

~~~powershell
.\.venv\Scripts\python.exe -m monsoon evaluate --manual-reviews path/to/completed_scores.csv --reviewer reviewer-id
~~~

The supplied corpus contains templates, so citation validity remains unavailable. The released report leaves manual actionability blank pending a human review. Reviewers can score a cautious fallback using the same rubric.

## Failure analysis

The official Kerala onset dates in both ablation years fall after the rainfall-only detector’s onset transition. On the official days it already reports the normal phase. The detector uses a persistence proxy derived from gridded rainfall, and the independent onset comparison shows the size and direction of the timing errors. [Onset figure](../reports/evaluation/kerala_onset_timing.svg)

The Wayanad case pairs the lead forecast with the target date’s archived district-mean observation. The verified workflow approved a low alert probability with caveats, and the observed district day exceeded the heavy-rain threshold. Verification tests agreement and provenance. It cannot supply weather information missing from the predictors or recover localized extremes. [Case findings](../reports/ablation/summary.md)

The tool-free baseline repeated prompt dates, gave a rainfall range for the issue date in place of the requested target day, and described heavy-rain risk in millimetres. The example illustrates the need for dated tool evidence and a probability unit. The three Kerala cases are a small purposive sample. The Karnataka and Kerala held-out tables provide the wider quantitative comparison. [Case outputs](../reports/ablation/details.json)
