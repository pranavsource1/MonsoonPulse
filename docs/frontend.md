# Monsoon Atlas frontend

Use Node.js 22.19 or later. Prepare the backend artifacts and start FastAPI from the project root.

~~~powershell
.\.venv\Scripts\python.exe -m monsoon serve
~~~

In a second PowerShell session, run Vite from the project root.

~~~powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
~~~

Open [Monsoon Atlas](http://127.0.0.1:5173/). Vite proxies weather requests to the local FastAPI server on port 8000. Use [the backend settings guide](api.md) to configure live provisional weather. Copy [the frontend settings example](../frontend/.env.example) to `.env.local` to change the proxy target, API base, demo preference, or archive date. Keep both servers on localhost for the prototype.

## Using the dashboard

- Select the state and district. It starts in Mysuru, Karnataka. Kerala opens in Wayanad. The district map, forecast, and advisory share the current selection.
- Open the daily table to inspect the forecast interval and probability for a specific date. The status card labels the scope of the phase, the criteria used, and the source observation time.
- Use the district picker or ranking table for a keyboard alternative to clicking the map. Map colours show probability thresholds and median rainfall categories. The text legend and district detail identify the same categories. These are prototype rankings.
- Select an advisory audience and use **Why this advice?** to inspect the verifier checks and evidence trace. Recommendations expand to show citations when reviewed guidance supports them.
- Ask an English question about one state or district in **Weather chat**. The chat presents the verified stream, shows a fallback when evidence is insufficient, and can open the dashboard for the returned region and archive issue date.
- **Model evaluation** reads the saved scores from the API. The calibration chart shows observed coverage of the nominal 80% rainfall interval by lead day. The ablation table uses the case report for the active model registry.

## Historical demo

New sessions start in **Live**. The mode selector remembers a user's choice. Select **Historical demo** for the dated IMD replay, or **Live** to leave any dated dashboard link. Chat uses the selected district and then follows the region of the last successful reply. Changing modes starts a fresh conversation. During an internet outage the local servers can replay the IMD archive and search the registered guidance. If the API also becomes unavailable, the browser can show previously saved dashboard replays. New chats and audit lookups require the API.

To regenerate the map layers after changing boundary inputs, run the following from the repository root.

~~~powershell
.\.venv\Scripts\python.exe scripts/prepare_dashboard_map.py
~~~

Attribution and licensing are included with the [district layers](../frontend/public/maps/README.txt).

## Run the checks

Run these commands from the frontend directory.

~~~powershell
npm.cmd test
npm.cmd run build
npm.cmd run test:browser
~~~

The browser checks start the built Vite preview and a separate local API on ports 4173 and 8766. They use an installed Google Chrome and the existing trained and archived data. They exercise the real pilot workflows on desktop and a phone-sized viewport and check them with axe.

Set `$env:MONSOON_E2E_LIVE='1'` before running the browser checks to include the current Open-Meteo feed, a switch from an archived link, and a follow-up question for the selected district.

For Lighthouse, start the API on port 8000 and serve the production build with `npm.cmd run preview`. Run `npm.cmd run lighthouse` from the frontend. The script writes [a Markdown summary](../reports/frontend/lighthouse.md) and the scores in JSON.
