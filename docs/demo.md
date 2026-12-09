# Four-minute demo

Start the API and Vite in the prepared workspace. Open the dashboard, select **Live**, and check the issue date. To prepare for an internet outage, open **Historical demo** once and return to **Live**. [Quickstart](../README.md)

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:45 | In **Live**, open Mysuru. Show the issue date, daily rainfall estimate and first forecast date. | Open-Meteo supplies provisional estimates for the last completed day in India. The first forecast is for the following day. |
| 0:45–1:30 | Open **Daily forecast values**, then choose Kerala and Wayanad. Select a district in **District alert map** and read its probability and risk label. | The chart gives a median and interval by lead. The map ranks districts using the first three lead days. |
| 1:30–2:15 | Choose **Farmer** under **Verified advisory**. Expand a source passage, open **Why this advice?**, and inspect the checks. | The audit ties the recommendation to its passage and the rainfall numbers to the registered model. |
| 2:15–3:10 | In **Weather chat**, ask **How can I protect my maize crop from heavy rain?** Then ask **What about tomorrow?** | Chat uses the selected district, shows supporting sources and gives a dated forecast for the follow-up. |
| 3:10–4:00 | Select **Historical demo**, return to the dashboard and open the phase criteria. Then open **Model evaluation** and show the Wayanad case. | The archived IMD grid supports a rainfall-only phase assessment. The event replay documents a missed heavy-rain alert. |

For an internet outage keep both local servers running. The archive, map shapes, fonts and template provider run locally. If the API also goes down, reopen the replay in the same browser to show the cached dashboard and previously opened results. The chat and new audit requests require the local server. The figures and case report can be opened directly from the workspace. [Results and figures](../reports/evaluation/results.md) · [Case findings](../reports/ablation/summary.md)
