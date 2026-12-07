# Four-minute demo

Before presenting, start the API and Vite using the README. Open the dashboard once in the presentation browser to save the historical replay. Leave Demo mode on. [Quickstart](../README.md)

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:45 | Open Mysuru, Karnataka and point to the historical date banner, phase card and observed-versus-target criteria. | The district forecast and statewide phase report use a dated archived request. The mode badge identifies the rainfall-only method. |
| 0:45–1:30 | Open **Daily forecast values**, then choose Kerala and Wayanad. Select a district in **District alert map** and read its probability and risk label. | The chart gives a median and interval by lead. The map ranks districts using the first three lead days. |
| 1:30–2:15 | Choose **Farmer** under **Verified advisory**. Open **Why this advice?**, then expand a Verifier check and a tool call. | The audit ties the phase and forecast to the data and registry. With the supplied templates the system reports that verified guidance is unavailable. |
| 2:15–3:10 | Go to **Weather chat**. Send the suggested Mysuru prompt, then send **What is the weather?** | The first reply streams after verification. The second has no resolvable region, so the Verifier displays a cautious fallback. |
| 3:10–4:00 | Open **Model evaluation**. Show interval coverage, phase confusion and ablation, then open the Wayanad case findings. | The pilot misses the archived Wayanad alert at the selected lead. The tool-free text also gives the wrong unit for risk. |

For an internet outage keep both local servers running. The archive, map shapes, fonts and template provider run locally. If the API also goes down, reopen the replay in the same browser to show the cached dashboard and previously opened results. The chat and new audit requests require the local server. The figures and case report can be opened directly from the workspace. [Results and figures](../reports/evaluation/results.md) · [Case findings](../reports/ablation/summary.md)
