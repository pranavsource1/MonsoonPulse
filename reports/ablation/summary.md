# Historical event ablation

Forecast registry 20261206T172841-5f3af3b0. Timings exclude model startup.
The full pipeline uses verified template rendering and the registered knowledge base.

| Variant | Responses | Numeric fidelity | Citations | Consistency | Manual actionability | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| full agentic pipeline | 3 | 100.0% (228) | — | 100.0% (3) | — | 112.2 |
| standalone predictor | 3 | 100.0% (168) | — | 100.0% (3) | — | 35.1 |
| single prompt llm | 3 | 41.2% (17) | — | 66.7% (3) | — | 7918.5 |

Parentheses give the denominators. An em dash represents an unavailable score.
Single-prompt text is experimental model output. Use the event notes and verified sources for evidence.

## Event notes

- **kerala-onset-2024** · Issue 2024-05-30, event 2024-05-30. The detector returned normal on the issue day. [IMD report](https://mausam.imd.gov.in/Forecast/marquee_data/Special%20Press%20Release.pdf#page=3)
- **kerala-onset-2025** · Issue 2025-05-24, event 2025-05-24. The detector returned normal on the issue day. [IMD report](https://mausam.imd.gov.in/Forecast/marquee_data/Special%20Press%20Release.pdf#page=3)
- **wayanad-heavy-rain-2024** · Issue 2024-07-28, event 2024-07-30. The detector returned normal on the issue day. The archived lead-2 median was 5.4 mm with heavy-rain probability 0.7% against an alert threshold of 20.0%. District-average gridded rainfall was 96.7 mm on the target date. The model missed the heavy-rain alert at this lead. IMD's episode report describes local rainfall during a different window. [IMD report](https://mausam.imd.gov.in/imd_latest/monsoonreport2024.pdf#page=121)

See the [rubric and protocol](../../docs/evaluation.md) for interpretation.
