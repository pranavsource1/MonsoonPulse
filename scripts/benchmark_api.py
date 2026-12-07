"""Measure warm dashboard response time and time to the first verified SSE token."""

import argparse
import json
import os
import statistics
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from time import perf_counter, sleep
from urllib.parse import urlsplit

import httpx


def ready(client, child):
    start = perf_counter()
    while perf_counter() - start < 60:
        if child is not None and child.poll() is not None:
            raise RuntimeError(f"Local server exited with status {child.returncode}")
        try:
            response = client.get("health", timeout=2)
            if response.is_success and response.json()["status"] == "ok":
                return response.json()
        except httpx.HTTPError:
            pass
        sleep(0.4)
    raise RuntimeError("Weather API did not become ready")


def first_token(client, payload):
    start = perf_counter()
    first = None
    final = None
    event = ""
    with client.stream("POST", "chat", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data: "):
                if event == "token" and first is None:
                    item = json.loads(line.removeprefix("data: "))
                    if not item["text"]:
                        raise RuntimeError("Received an empty chat token")
                    first = (perf_counter() - start) * 1000
                elif event == "result":
                    final = json.loads(line.removeprefix("data: "))
    if first is None or final is None or final["outcome"] == "FALLBACK":
        raise RuntimeError("Chat did not produce a verified forecast")
    return first, final["run_id"]


def timed(client, method, path, params, payload=None):
    start = perf_counter()
    answer = client.request(method, path, params=params, json=payload)
    answer.raise_for_status()
    data = answer.json()
    if data.get("outcome") == "FALLBACK":
        raise RuntimeError(f"{path} returned a fallback")
    if path == "alerts" and not data["districts"]:
        raise RuntimeError("The benchmark issue date has no eligible alert ranking")
    return (perf_counter() - start) * 1000


def measure(client, issue, samples, health):
    chat = {"message": f"Will it rain in Mysuru on {issue}?"}
    _, run_id = first_token(client, chat)
    options = {"issue_date": issue}
    cases = {
        "regions": ("GET", "regions", {}, None),
        "status": ("GET", "status/kerala/wayanad", options, None),
        "forecast": ("GET", "forecast/karnataka/mysuru", options, None),
        "alerts": ("GET", "alerts", options, None),
        "advisory": (
            "POST",
            "advisory",
            {},
            {
                "region": "kerala/wayanad",
                "issue_date": issue,
                "persona": "farmer",
            },
        ),
        "audit": ("GET", f"runs/{run_id}", {}, None),
        "models": ("GET", "models", {}, None),
        "evaluation": ("GET", "evaluation", {}, None),
    }
    for case in cases.values():
        timed(client, *case)
    values = {name: [] for name in [*cases, "chat_first_token"]}
    for _ in range(samples):
        for name, case in cases.items():
            values[name].append(timed(client, *case))
        first, _ = first_token(client, chat)
        values["chat_first_token"].append(first)
    return {
        "measured_at": datetime.now(UTC).isoformat(),
        "model_registry_id": health["model_registry_id"],
        "issue_date": issue,
        "workload": "Warm sequential local HTTP, historical archive, verified chat SSE",
        "target_ms": 10000,
        "endpoints": {
            name: {
                "n": len(times),
                "median_ms": round(statistics.median(times), 3),
                "p95_ms": round(statistics.quantiles(times, n=100, method="inclusive")[94], 3),
                "max_ms": round(max(times), 3),
            }
            for name, times in values.items()
        },
    }


def write_report(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# API latency benchmark",
        "",
        f"Workload: {result['workload']}.",
        f"Historical issue date: {result['issue_date']}.",
        f"Model registry: `{result['model_registry_id']}`.",
        f"Target p95: {result['target_ms']} ms.",
        "",
        "| Operation | Samples | Median (ms) | p95 (ms) | Maximum (ms) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, row in result["endpoints"].items():
        lines.append(
            f"| {name} | {row['n']} | {row['median_ms']:.1f} | "
            f"{row['p95_ms']:.1f} | {row['max_ms']:.1f} |"
        )
    lines += [
        "",
        "The workload reuses a prepared model and local cache. The chat sample times "
        "the first data event after verification. These timings do not describe live-provider "
        "calls, network deployment, cold startup or concurrent traffic.",
    ]
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765/api/v1")
    parser.add_argument("--issue-date", type=date.fromisoformat, default=date(2021, 8, 1))
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--output", type=Path, default=Path("reports/benchmark/api_latency.json"))
    parser.add_argument("--launch", action="store_true", help="Launch a local Uvicorn child")
    args = parser.parse_args()
    if args.samples < 5:
        parser.error("--samples must be at least 5")
    child = None
    if args.launch:
        url = urlsplit(args.base_url)
        if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost"} or not url.port:
            parser.error("--launch needs a loopback HTTP URL with an explicit port")
        env = {
            **os.environ,
            "MONSOON_LLM_PROVIDER": "template",
            "MONSOON_API_SCHEDULE": "false",
            "MONSOON_API_RATE_LIMIT": str(max(1000, 10 * args.samples)),
        }
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "monsoon",
                "serve",
                "--host",
                url.hostname,
                "--port",
                str(url.port),
            ],
            env=env,
            creationflags=flags,
        )
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/") + "/", timeout=25) as client:
            health = ready(client, child)
            result = measure(client, args.issue_date.isoformat(), args.samples, health)
        write_report(args.output, result)
        print(args.output.with_suffix(".md").read_text(encoding="utf-8"))
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
