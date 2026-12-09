# Weather API

From the repository root, run the data, detection and training workflows before starting the API. The server loads the saved models into memory at startup. It reads the saved prediction and detection reports for evaluation.

```powershell
.\.venv\Scripts\python.exe -m monsoon serve
```

With GNU Make, use `make serve`. The server listens at `http://127.0.0.1:8000` by default. Open [Swagger UI](http://127.0.0.1:8000/docs) or download the [OpenAPI schema](http://127.0.0.1:8000/openapi.json).

## Endpoints

Every endpoint below starts with `/api/v1`. Use the state or district IDs from `/regions`. A district ID includes its state, for example `kerala/wayanad`.

| Method and path | Response |
| --- | --- |
| `GET /health` | Readiness and the loaded model registry ID |
| `GET /regions` | Prepared states and their districts |
| `GET /status/{region}` | Detected monsoon phase, criteria and data freshness |
| `GET /forecast/{region}` | District forecasts for leads 1 to 7, with low, median and high rainfall in mm and heavy-rain probability |
| `GET /alerts` | Districts ranked by peak heavy-rain probability in leads 1 to 3, optionally filtered by `state` |
| `POST /advisory` | Verified advisory for a region and persona, with evidence, recommendations, citations and caveats when available |
| `POST /chat` | Verified response streamed as server-sent events |
| `GET /runs/{run_id}` | Original graph input, tool calls, decisions and final result |
| `GET /models` | Registry, validation scores and selected models by state and lead |
| `GET /evaluation` | Saved prediction and detection metrics and the latency report. Unavailable reports return `null`. |

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$api/health"
Invoke-RestMethod "$api/status/kerala/wayanad?issue_date=2021-08-01"
$forecast = Invoke-RestMethod "$api/forecast/kerala/wayanad?issue_date=2021-08-01"
Invoke-RestMethod "$api/runs/$($forecast.run_id)"
Invoke-RestMethod "$api/alerts?state=kerala&issue_date=2021-08-01"
Invoke-RestMethod "$api/advisory" -Method Post -ContentType 'application/json' -Body '{"region":"kerala/wayanad","issue_date":"2021-08-01","persona":"farmer"}'
'{"message":"Will it rain in Mysuru on 2021-08-01?"}' | curl.exe -sN --json '@-' "$api/chat"
```

The `issue_date` is the last completed day used as model input. Lead 1 is the next calendar day. An omitted issue date requests the most recent completed day in `Asia/Kolkata` by default. Read `source_issue_date` and `data_freshness.observed_at` to see which day's data supports the response. An explicit archive date is a historical replay. Model probabilities range from 0 to 1.

HTTP failures return `error.code`, `error.message`, `error.request_id` and `error.details`. The same request ID appears in `X-Request-ID`. Readiness and storage failures return 503. Rate-limited requests return 429 and a `Retry-After` header in seconds. Insufficient weather evidence is a successful HTTP response with the graph outcome `FALLBACK`. Display its notices and follow the latest official IMD bulletin.

## Chat events

Send a JSON body with `message` and optional `region`, `context_region`, `issue_date` and `persona`. Use `context_region` for the selected dashboard district or the previous reply's region. An explicitly named place in the question takes precedence over this conversational default. The POST streams verified text followed by the structured result.

1. Each `token` event contains JSON with a `text` fragment. Append the fragments in arrival order.
2. The `result` event contains the complete graph result. Render recommendations with their citation metadata by matching each recommendation's `citations` entries to `advisory.citations[].chunk_id`. Use `run_id` to request the audit trace. A fallback includes its notices and verifier assessment.

## Cache and configuration

Copy `.env.example` to `.env` to change API host, port, CORS origins, rate limits, cache duration or the optional background schedule. Environment variables take precedence over `.env`. CORS allows the local Vite development origins by default. Run the server on loopback for the college prototype. Run traces include the request text and tool outputs.

The API keeps recent verified status and forecast responses in memory for 60 seconds by default. It can also reuse a verified state forecast from SQLite for a district view when all seven district leads are present and the saved run matches the loaded model registry. The run link opens the original audited response. A last verified snapshot preserves its source date and is labeled stale. Current alert rankings exclude stale results. Check `scopes` for freshness, eligibility and trace links. The alert threshold comes from the Verifier configuration. These are prototype alerts. Follow official IMD warnings.

To precompute archived state forecasts, run `python -m monsoon schedule --once --date 2021-08-01` in the project environment. `MONSOON_API_SCHEDULE=true` enables daily refresh for a single server process. Live weather uses Open-Meteo by default. With provisional input, `observations` carries each district's issue-day rainfall and available temperatures. A gridded phase is returned when the corresponding IMD evidence exists. [Scheduler](agents.md)

## Measure latency

```powershell
.\.venv\Scripts\python.exe scripts/benchmark_api.py --launch --samples 20
```

The script starts and stops a temporary loopback server, uses the template provider and writes `reports/benchmark/api_latency.json` and `reports/benchmark/api_latency.md`. It measures complete dashboard responses and time to the first verified chat token. The default workload uses a warm, sequential replay of the 2021-08-01 archive. To time an existing server, omit `--launch` and set `--base-url`. Allow for at least nine requests per sample plus warm-up when setting the rate limit.
