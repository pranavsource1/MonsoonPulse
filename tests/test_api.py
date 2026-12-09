"""Contract tests for the versioned API using synthetic graph fixtures."""

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_agents import ISSUE, ROOT, build_graph

from monsoon.agents.settings import load_agent_settings, load_verifier_settings
from monsoon.agents.state import Intent, WeatherRequest
from monsoon.api.app import create_app
from monsoon.api.schemas import RegistryView
from monsoon.api.service import WeatherService
from monsoon.api.settings import APISettings
from monsoon.detection.rules import Phase
from monsoon.rag.settings import load_rag_settings

BASE = "/api/v1"
QUERY = {"issue_date": ISSUE.isoformat()}


@pytest.fixture
def api(tmp_path):
    def make(**kwargs):
        config = APISettings(
            benchmark_report=tmp_path / "benchmark.json",
            ablation_report=tmp_path / "ablation.json",
            rate_limit=kwargs.pop("rate_limit", 180),
        )
        engine, source, audit, _, _ = build_graph(
            tmp_path,
            load_verifier_settings(ROOT / "configs/verifier.yaml"),
            load_rag_settings(ROOT / "configs/rag.yaml"),
            **kwargs,
        )
        registry = RegistryView(
            run_id="fixture-registry",
            training=(2000, 2018),
            validation=(2019, 2021),
            states=["Karnataka", "Kerala"],
            input_hashes={"data": "fixture"},
            seed=42,
            settings={},
            hyperparameters={},
            training_cv={},
            selected_by_region_and_lead={},
            validation_metrics=[],
            heavy_threshold_mm=64.5,
            imd_threshold_source="https://example.invalid",
        )
        service = WeatherService(
            engine,
            registry,
            config,
            load_agent_settings(ROOT / "configs/agents.yaml"),
            registry.states,
            detection={"run_id": "fixture"},
        )
        return create_app(config, lambda _: service), service, source, audit

    return make


def test_regions_health_models_and_openapi(api):
    app, service, _, _ = api()
    with TestClient(app) as client:
        ready = client.get(f"{BASE}/health")
        assert ready.json()["model_registry_id"] == "fixture-registry"
        states = client.get(f"{BASE}/regions").json()["states"]
        assert [row["id"] for row in states] == ["karnataka", "kerala"]
        assert states[1]["districts"][0]["id"] == "kerala/wayanad"
        assert client.get(f"{BASE}/models").json()["states"] == ["Karnataka", "Kerala"]
        service.settings.benchmark_report.write_text('{"workload":"fixture"}', encoding="utf-8")
        result = client.get(f"{BASE}/evaluation").json()
        assert result["prediction"] is None
        assert result["detection"]["run_id"] == "fixture"
        assert result["latency"]["workload"] == "fixture"
        assert result["ablation"] is None
        schema = client.get("/openapi.json").json()["paths"]
        assert f"{BASE}/forecast/{{region}}" in schema
        assert "text/event-stream" in schema[f"{BASE}/chat"]["post"]["responses"]["200"]["content"]


def test_evaluation_serves_only_ablation_for_the_loaded_registry(api):
    app, service, _, _ = api()
    report = {
        "registry_id": "retired-registry",
        "baseline_model": None,
        "baseline_revision": None,
        "manual_reviewer": None,
        "cases": [],
        "rows": [],
    }
    with TestClient(app) as client:
        service.settings.ablation_report.write_text(json.dumps(report), encoding="utf-8")
        assert client.get(f"{BASE}/evaluation").json()["ablation"] is None
        report["registry_id"] = service.registry.run_id
        service.settings.ablation_report.write_text(json.dumps(report), encoding="utf-8")
        assert client.get(f"{BASE}/evaluation").json()["ablation"] == report


def test_dashboard_reuses_state_run_and_scopes_to_district(api):
    app, service, source, _ = api()
    seeded = service.runtime.run(
        WeatherRequest(
            region="Kerala", issue_date=ISSUE, intent=Intent.ADVISORY, query="Fixture guidance"
        )
    )
    assert seeded.advisory is not None
    before = source.calls
    with TestClient(app) as client:
        for _ in range(2):
            result = client.get(f"{BASE}/forecast/kerala/wayanad", params=QUERY).json()
            assert result["run_id"] == seeded.run_id
            assert result["advisory"] is None
            assert {day["district_id"] for day in result["forecasts"]} == {"kerala/wayanad"}
            assert [day["lead"] for day in result["forecasts"]] == list(range(1, 8))
        phase = client.get(f"{BASE}/status/kerala/wayanad", params=QUERY).json()
        assert phase["run_id"] == seeded.run_id and phase["phase"]["region"] == "kerala"
        assert phase["forecasts"] == []
        audit = client.get(f"{BASE}/runs/{seeded.run_id}").json()
        assert audit["result"]["run_id"] == seeded.run_id
    assert source.calls == before


def test_alerts_rank_the_first_three_leads_and_filter_state(api):
    app, service, _, _ = api(p=0.3)
    for name in ("Kerala", "Karnataka"):
        service.runtime.run(WeatherRequest(region=name, issue_date=ISSUE, intent=Intent.FORECAST))
    with TestClient(app) as client:
        result = client.get(f"{BASE}/alerts", params=QUERY).json()
        assert [item["district_id"] for item in result["districts"]] == [
            "karnataka/mysuru",
            "kerala/wayanad",
        ]
        assert all(
            item["lead"] == 1 and item["meets_alert_threshold"] for item in result["districts"]
        )
        only = client.get(f"{BASE}/alerts", params={**QUERY, "state": "Kerala"}).json()
        assert len(only["districts"]) == 1 and only["scopes"][0]["region"] == "kerala"
        invalid = client.get(f"{BASE}/alerts", params={**QUERY, "state": "kerala/wayanad"})
        assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_state"


def test_stale_forecasts_are_labeled_and_excluded_from_current_alerts(api):
    app, service, source, _ = api()
    service.agent_settings.open_meteo.enabled = False
    old = ISSUE - timedelta(days=4)
    prior = service.runtime.run(
        WeatherRequest(region="Kerala", issue_date=old, intent=Intent.FORECAST)
    )
    point = source.calls
    with TestClient(app) as client:
        retained = client.get(f"{BASE}/forecast/kerala/wayanad").json()
        assert retained["run_id"] == prior.run_id
        assert retained["source_issue_date"] == old.isoformat()
        assert retained["requested_issue_date"] == ISSUE.isoformat()
        assert retained["data_freshness"]["status"] == "stale"
        result = client.get(f"{BASE}/alerts", params={"state": "Kerala"}).json()
        assert result["districts"] == [] and result["scopes"][0]["eligible"] is False
    assert source.calls == point


def test_advisory_and_chat_produce_audited_final_results(api):
    app, _, _, _ = api()
    with TestClient(app) as client:
        response = client.post(
            f"{BASE}/advisory",
            json={"region": "Wayanad", "persona": "farmer", **QUERY},
        )
        assert response.status_code == 200
        assert response.json()["advisory"]["citations"][0]["chunk_id"] == "fixture:sample"
        with client.stream(
            "POST",
            f"{BASE}/chat",
            json={"message": f"Will it rain in Mysuru on {ISSUE}?"},
        ) as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            lines = list(stream.iter_lines())
        assert lines[0] == "event: token"
        final = json.loads(lines[lines.index("event: result") + 1].removeprefix("data: "))
        assert len(final["forecasts"]) == 7
        audit = client.get(f"{BASE}/runs/{final['run_id']}").json()
        assert audit["request"]["query"].startswith("Will it rain")


def test_chat_keeps_recommendations_with_citations_in_final_event(api):
    app, _, _, _ = api()
    with TestClient(app) as client:
        response = client.post(
            f"{BASE}/chat",
            json={"message": "What should I do about rain in Wayanad?", **QUERY},
        )
        assert response.status_code == 200
        lines = response.text.splitlines()
        final_index = lines.index("event: result")
        advisory = json.loads(lines[final_index + 1].removeprefix("data: "))["advisory"]
        recommendation = advisory["recommendations"][0]
        assert recommendation["text"] == "Inspect drainage before heavy rain."
        assert recommendation["citations"] == [advisory["citations"][0]["chunk_id"]]
        tokens = [
            json.loads(line.removeprefix("data: "))["text"]
            for line in lines[:final_index]
            if line.startswith("data: ")
        ]
        assert recommendation["text"] not in "".join(tokens)


def test_chat_streams_safe_fallback_after_conflict(api):
    app, _, _, _ = api(stage=Phase.BREAK, p=0.9)
    with TestClient(app) as client:
        response = client.post(f"{BASE}/chat", json={"message": "Rainfall in Wayanad?", **QUERY})
        lines = response.text.splitlines()
        result = json.loads(lines[lines.index("event: result") + 1].removeprefix("data: "))
        assert result["outcome"] == "FALLBACK"
        assert result["forecasts"] == [] and result["advisory"] is None
        assert "Forecast confidence is low" in response.text


def test_error_envelope_and_cors(api):
    app, _, _, _ = api()
    with TestClient(app) as client:
        origin = "http://localhost:5173"
        unknown = client.get(f"{BASE}/forecast/unknown", headers={"Origin": origin})
        assert unknown.status_code == 404
        assert unknown.headers["access-control-allow-origin"] == origin
        assert unknown.json()["error"]["code"] == "region_not_found"
        assert unknown.json()["error"]["request_id"] == unknown.headers["x-request-id"]
        invalid = client.get(f"{BASE}/forecast/Kerala", params={"issue_date": "bad"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["details"][0]["field"] == "query.issue_date"
        empty = client.post(f"{BASE}/chat", json={"message": "  "})
        assert empty.status_code == 422
        missing = client.get(f"{BASE}/runs/{'a' * 32}")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "run_not_found"
        cors = client.options(
            f"{BASE}/chat",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert cors.status_code == 200


def test_request_limit_and_degraded_readiness(api):
    app, _, _, _ = api(rate_limit=2)
    with TestClient(app) as client:
        assert client.get(f"{BASE}/health").status_code == 200
        assert client.get(f"{BASE}/regions").status_code == 200
        limited = client.get(f"{BASE}/regions")
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert limited.json()["error"]["code"] == "rate_limited"

    def unavailable(_):
        raise OSError("No fixture artifacts")

    with TestClient(create_app(APISettings(), unavailable)) as client:
        health = client.get(f"{BASE}/health")
        assert health.status_code == 503
        assert health.json()["error"]["code"] == "service_unavailable"
        assert health.json()["error"]["request_id"] == health.headers["x-request-id"]
        missing = client.get(f"{BASE}/regions")
        assert missing.status_code == 503
        assert missing.json()["error"]["code"] == "service_unavailable"
