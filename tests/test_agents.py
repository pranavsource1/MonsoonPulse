"""Verifier and graph scenarios using explicitly synthetic test inputs."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from shapely.geometry import box

from monsoon.agents.audit import AuditStore
from monsoon.agents.graph import WeatherGraph
from monsoon.agents.routing import RouteError, parse_query
from monsoon.agents.schedule import refresh, scheduler
from monsoon.agents.settings import load_agent_settings, load_verifier_settings
from monsoon.agents.state import (
    DistrictInfo,
    FeatureRow,
    Intent,
    ModelQuality,
    Outcome,
    Snapshot,
    WeatherRequest,
)
from monsoon.agents.verifier import (
    assess,
    check_break,
    check_citations,
    check_direction,
    check_freshness,
    check_numbers,
    check_phase,
    check_sowing,
    check_width,
)
from monsoon.agents.weather import ArchiveWeather, WeatherUnavailable, fetch_open_meteo
from monsoon.data.aggregation import District
from monsoon.detection.rules import Mode, Phase, PhaseResult
from monsoon.prediction.runtime import ForecastDay
from monsoon.rag.advisory import SOURCE_RATIONALE, compose
from monsoon.rag.cli import cli as preview_cli
from monsoon.rag.contracts import (
    AdvisoryRequest,
    Chunk,
    Citation,
    ForecastEvidence,
    Freshness,
    Persona,
    PhaseEvidence,
    Recommendation,
    RetrievedChunk,
    ToolEvidence,
)
from monsoon.rag.settings import load_rag_settings

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2025, 8, 3, 12, tzinfo=UTC)
ISSUE = date(2025, 8, 2)
ZONE = ZoneInfo("Asia/Kolkata")
DISTRICTS = [
    DistrictInfo(id="karnataka/mysuru", name="Mysuru", state="Karnataka"),
    DistrictInfo(id="kerala/wayanad", name="Wayanad", state="Kerala"),
]


@pytest.fixture
def verifier():
    return load_verifier_settings(ROOT / "configs/verifier.yaml")


@pytest.fixture
def rag():
    return load_rag_settings(ROOT / "configs/rag.yaml")


def phase(scope="kerala", stage=Phase.ACTIVE, issue=ISSUE):
    return PhaseResult(
        region=scope,
        date=issue,
        phase=stage,
        rule_phase=stage,
        mode=Mode.RAINFALL_ONLY,
        confidence=0.8,
        criteria=[],
        caveats=[],
        onset_date=None,
        days_since_onset=None,
    )


def forecast(district="kerala/wayanad", issue=ISSUE, lead=1, p=0.35, high=35, med=8):
    return ForecastDay(
        district_id=district,
        issue_date=issue,
        valid_date=issue + timedelta(days=lead),
        lead=lead,
        model="fixture",
        point_mm=med,
        low_mm=0,
        median_mm=med,
        high_mm=high,
        heavy_probability=p,
        median_category="below_heavy",
    )


def evidence(phase_value=None, row=None, freshness="current", observed=NOW):
    return ToolEvidence(
        forecast=ForecastEvidence(tool_call_id="test:forecast", values=[row or forecast()]),
        phase=PhaseEvidence(tool_call_id="test:phase", value=phase_value or phase()),
        data_freshness=Freshness(status=freshness, observed_at=observed),
    )


def request():
    return AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query="Crop outlook")


def cited(text):
    citation = Citation(
        chunk_id="fixture:sample",
        doc_id="fixture",
        title="Synthetic test fixture",
        publisher="Fixture publisher",
        url="https://example.invalid/flood",
        section="Fixture paragraph",
        page=1,
    )
    return RetrievedChunk(
        chunk=Chunk(
            citation=citation,
            text=text,
            personas=[Persona.FARMER],
            regions=["kerala"],
            topics=["weather"],
            guidance=True,
        ),
        similarity=0.8,
    )


class FixtureStore:
    has_sources = True

    def __init__(self, text):
        self.match = cited(text)

    def search(self, *args, **kwargs):
        return [self.match]


def test_heavy_rain_during_break(verifier):
    conflict = check_break(evidence(phase(stage=Phase.BREAK)), verifier)
    assert not conflict.passed and conflict.retry_agent == "prediction"
    assert check_break(evidence(phase(stage=Phase.ACTIVE)), verifier).passed


def test_sowing_block_and_negative_action(verifier, rag):
    tool = evidence()
    for text, ok in [("Sow the field now.", False), ("Do not start irrigation.", True)]:
        draft = compose(request(), tool, FixtureStore(text), rag)
        assert check_sowing(tool, draft, verifier).passed is ok


def test_advice_direction_in_both_directions(verifier, rag):
    for row, text in [
        (forecast(), "Dry weather is expected."),
        (forecast(p=0.02, high=2, med=1), "Heavy rainfall is expected."),
    ]:
        tool = evidence(row=row)
        draft = compose(request(), tool, FixtureStore(text), rag)
        assert not check_direction(tool, draft, verifier).passed


def test_phase_disagreement_is_a_warning(verifier):
    value = phase().model_copy(update={"disagreement": True, "classifier_probability": 0.9})
    result = check_phase(evidence(value), verifier)
    assert not result.passed and result.severity == "warning"


def test_freshness_and_interval_penalties(verifier):
    old = evidence(freshness="provisional", observed=NOW - timedelta(hours=30))
    assert "older" in check_freshness(old, NOW, verifier).reason
    stale = evidence(freshness="stale", observed=NOW - timedelta(days=10))
    assert "stale" in check_freshness(stale, NOW, verifier).reason
    narrow = evidence(row=forecast(high=9))
    assert check_width(narrow, verifier).passed
    wide = evidence(row=forecast(high=90))
    assert not check_width(wide, verifier).passed
    quality = [ModelQuality(region="kerala", lead=1, model="fixture", skill=0.2, coverage=0.8)]
    before = assess(narrow, None, None, quality, NOW, verifier)
    after = assess(wide, None, None, quality, NOW, verifier)
    assert before.components["skill"] == pytest.approx(0.6)
    assert before.components["interval_calibration"] == 1
    assert after.confidence == pytest.approx(before.confidence * 0.8)


def test_grounding_rechecks_tool_values_and_citation_sources(rag):
    tool = evidence()
    reply = compose(request(), tool, FixtureStore("Inspect drainage before heavy rain."), rag)
    assert check_citations(reply).passed
    assert check_numbers(request(), tool, reply).passed
    reply.advisory.facts[0] = reply.advisory.facts[0].model_copy(update={"value": 999.0})
    assert not check_numbers(request(), tool, reply).passed
    reply.advisory.recommendations[0] = Recommendation(
        text="Sow the field now.",
        rationale=SOURCE_RATIONALE,
        citations=["fixture:sample"],
    )
    assert not check_citations(reply).passed


def test_route_english_and_reject_ambiguous_scope():
    aliases = {"Mysore": "karnataka/mysuru"}
    parsed = parse_query(
        WeatherRequest(query="What was the monsoon phase in Mysore on 2025-08-01?"),
        DISTRICTS,
        aliases,
        NOW,
        ZONE,
    )
    assert parsed.region == "karnataka/mysuru" and parsed.intent == Intent.STATUS
    assert parsed.issue_date == date(2025, 8, 1)
    with pytest.raises(RouteError, match="one supported"):
        parse_query(WeatherRequest(query="Mysuru and Wayanad"), DISTRICTS, aliases, NOW, ZONE)
    with pytest.raises(RouteError, match="completed"):
        parse_query(
            WeatherRequest(region="Kerala", issue_date=NOW.date()), DISTRICTS, {}, NOW, ZONE
        )


def test_chat_context_spelling_and_specific_district_aliases():
    districts = [
        *DISTRICTS,
        DistrictInfo(id="karnataka/bengaluru-urban", name="Bengaluru Urban", state="Karnataka"),
        DistrictInfo(id="karnataka/bengaluru-rural", name="Bengaluru Rural", state="Karnataka"),
    ]
    aliases = {
        "Bengaluru": "karnataka/bengaluru-urban",
        "Bangalore": "karnataka/bengaluru-urban",
        "Bangalore Rural": "karnataka/bengaluru-rural",
    }

    def route(question):
        request = WeatherRequest(query=question, context_region="kerala/wayanad")
        return parse_query(request, districts, aliases, NOW, ZONE)

    for city in ("bengaluru", "bengalruru", "benaglurur"):
        assert route(city + " weather").region == "karnataka/bengaluru-urban"
    assert route("Rain in Bangalore Rural?").region == "karnataka/bengaluru-rural"
    assert route("How will be the weather?").region == "kerala/wayanad"
    assert route("How can I protect my maize crop?").intent == Intent.ADVISORY
    assert route("Any guidance for rice?").region == "kerala/wayanad"
    assert route("What about tomorrow?").region == "kerala/wayanad"
    for question in (
        "Weather in Mumbai?",
        "Mumbai weather?",
        "What about Mumbai tomorrow?",
        "Compare Mysuru and Wayanad",
    ):
        with pytest.raises(RouteError, match="one supported"):
            route(question)
    with pytest.raises(RouteError, match="Hello"):
        route("hi")


class FakeSource:
    def __init__(self, stage):
        self.stage = stage
        self.fail = False
        self.calls = 0

    def fetch(self, plan, now):
        self.calls += 1
        if self.fail:
            raise WeatherUnavailable("Test source down")
        return Snapshot(
            region=plan.region,
            issue_date=plan.issue_date,
            observed_at=now - timedelta(hours=4),
            loaded_at=now,
            source="TEST_FIXTURE",
            freshness="current",
            historical=False,
            hashes={"data": "fixture"},
            phase=phase(plan.region, self.stage, plan.issue_date),
            rows=[
                FeatureRow(
                    district_id=item,
                    region=item.split("/")[0],
                    date=plan.issue_date,
                    phase=self.stage.value,
                    features={"rain_observed_mm": 8},
                )
                for item in plan.districts
            ],
        )

    def archived(self, plan, now, *, earlier=False):
        raise WeatherUnavailable("Fixture has no archive")


class MockLanguageModel:
    def __init__(self, passage):
        self.passage = passage
        self.calls = 0

    def generate(self, prompt):
        self.calls += 1
        return json.dumps(
            {
                "headline": "Rainfall outlook for farms",
                "recommendations": [
                    {
                        "text": self.passage,
                        "citations": ["fixture:sample"],
                        "rationale": SOURCE_RATIONALE,
                    }
                ],
            }
        )


def build_graph(tmp_path, verifier, rag, *, stage=Phase.ACTIVE, p=0.02, decide=None):
    source = FakeSource(stage)
    audit = AuditStore(tmp_path / "run.sqlite3", tmp_path / "audit.jsonl")
    predictions = []
    passage = "Inspect drainage before heavy rain."
    store = FixtureStore(passage)
    provider = MockLanguageModel(passage)

    def predict(snapshot):
        predictions.append(snapshot.issue_date)
        days = [
            forecast(row.district_id, snapshot.issue_date, lead, p=p, high=10)
            for row in snapshot.rows
            for lead in range(1, 8)
        ]
        quality = [
            ModelQuality(region=row.region, lead=lead, model="fixture", skill=0.2, coverage=0.8)
            for row in snapshot.rows
            for lead in range(1, 8)
        ]
        return days, quality, "fixture-registry"

    def default(request, state, deterministic):
        return compose(request, state.evidence, store, rag, None if deterministic else provider)

    graph = WeatherGraph(
        DISTRICTS,
        {"Mysore": "karnataka/mysuru"},
        source,
        predict,
        decide or default,
        audit,
        verifier,
        ZONE,
        lambda: NOW,
    )
    return graph, source, audit, provider, predictions


def test_verified_advisory_with_mocked_llm_and_two_audit_sinks(tmp_path, verifier, rag):
    graph, _, audit, provider, _ = build_graph(tmp_path, verifier, rag)
    result = graph.run(WeatherRequest(region="Wayanad", issue_date=ISSUE, intent=Intent.ADVISORY))
    assert result.outcome == Outcome.APPROVED
    assert len(result.forecasts) == 7 and provider.calls == 1
    assert result.advisory.recommendations[0].citations == ["fixture:sample"]
    record = audit.get(result.run_id)
    assert record.result == result
    assert record.events[1].details["snapshot"]["hashes"] == {"data": "fixture"}
    assert record.events[3].details["model_ids"] == ["fixture"]
    assert record.events[4].details["retrieved_chunk_ids"] == ["fixture:sample"]
    exported = [json.loads(line) for line in audit.jsonl.read_text().splitlines()]
    assert len(exported) == 1 and exported[0]["result"]["run_id"] == result.run_id
    assert audit.forecast("kerala/wayanad", ISSUE).run_id == result.run_id
    audit.flush_jsonl()
    assert len(audit.jsonl.read_text().splitlines()) == 1


def test_conflict_retries_prediction_once_and_withholds_output(tmp_path, verifier, rag):
    graph, _, audit, _, predictions = build_graph(
        tmp_path,
        verifier,
        rag,
        stage=Phase.BREAK,
        p=0.8,
    )
    result = graph.run(WeatherRequest(region="Kerala", intent=Intent.FORECAST))
    assert result.outcome == Outcome.FALLBACK
    assert predictions == [ISSUE, ISSUE]
    assert result.forecasts == [] and result.phase is None and result.advisory is None
    assert any("official IMD bulletin" in notice for notice in result.notices)
    record = audit.get(result.run_id)
    assert [e.details["retry_agent"] for e in record.events if e.agent == "verifier"] == [
        "prediction",
        None,
    ]
    assert audit.forecast("kerala", ISSUE) is None


def test_verifier_regenerates_only_the_advisory(tmp_path, verifier, rag):
    first = []

    def decide(req, state, deterministic):
        draft = compose(req, state.evidence, FixtureStore("Inspect drainage."), rag)
        first.append(deterministic)
        if not deterministic:
            draft.advisory.facts[0] = draft.advisory.facts[0].model_copy(update={"value": 999.0})
        return draft

    graph, _, _, _, predictions = build_graph(tmp_path, verifier, rag, decide=decide)
    reply = graph.run(WeatherRequest(region="Wayanad", intent=Intent.ADVISORY))
    assert reply.outcome == Outcome.APPROVED and first == [False, True]
    assert len(predictions) == 1


def test_last_good_data_and_status_only_route(tmp_path, verifier, rag):
    graph, source, audit, _, predictions = build_graph(tmp_path, verifier, rag)
    initial = graph.run(
        WeatherRequest(region="Kerala", issue_date=ISSUE - timedelta(days=3), intent=Intent.STATUS)
    )
    assert initial.phase and not predictions
    source.fail = True
    offline = graph.run(WeatherRequest(region="Kerala", intent=Intent.FORECAST))
    assert offline.outcome == Outcome.CAVEATS
    assert offline.data_freshness.status == "stale"
    assert offline.source_issue_date == initial.source_issue_date
    assert offline.data_freshness.observed_at == initial.data_freshness.observed_at
    assert audit.forecast("kerala", ISSUE) is None


def test_schedule_with_verified_forecast_cache(tmp_path, verifier, rag):
    graph, _, audit, _, _ = build_graph(tmp_path, verifier, rag)
    settings = load_agent_settings(ROOT / "configs/agents.yaml")
    job = scheduler(graph, ["Karnataka", "Kerala"], settings).get_job("pilot-daily-refresh")
    selected = job.trigger.get_next_fire_time(None, NOW)
    assert selected.hour == settings.schedule_hour
    assert selected.utcoffset() == timedelta(hours=5, minutes=30)
    results = refresh(graph, ["Karnataka", "Kerala"], ISSUE)
    assert len(results) == 2
    assert all(audit.forecast(result.region, ISSUE).run_id == result.run_id for result in results)


def test_live_outage_cannot_use_a_replay_and_retains_prior_live_data(tmp_path, verifier, rag):
    graph, source, audit, _, _ = build_graph(tmp_path, verifier, rag)
    plan = parse_query(WeatherRequest(region="Kerala"), DISTRICTS, {}, NOW, ZONE)
    replay = source.fetch(plan, NOW).model_copy(update={"historical": True})
    audit.save_snapshot(replay)
    source.fail = True
    missing = graph.run(WeatherRequest(region="Wayanad", intent=Intent.FORECAST))
    assert missing.outcome == Outcome.FALLBACK and not missing.forecasts
    audit.save_snapshot(replay.model_copy(update={"historical": False}))
    cached = graph.run(WeatherRequest(region="Wayanad", intent=Intent.FORECAST))
    assert cached.data_freshness.status == "stale" and len(cached.forecasts) == 7
    assert {row.district_id for row in cached.forecasts} == {"kerala/wayanad"}


def test_provisional_status_uses_actual_issue_day_observations(tmp_path, verifier, rag):
    graph, source, _, _, _ = build_graph(tmp_path, verifier, rag)
    original_fetch = source.fetch

    def fetch(plan, now):
        return original_fetch(plan, now).model_copy(
            update={"source": "OPEN_METEO_PROVISIONAL", "phase": None, "freshness": "provisional"}
        )

    source.fetch = fetch
    status = graph.run(WeatherRequest(region="Wayanad", intent=Intent.STATUS))
    assert status.outcome == Outcome.CAVEATS and status.phase is None
    assert status.observations[0].rainfall_mm == 8 and status.observations[0].date == ISSUE
    assert any(
        check.name == "phase_coverage" and not check.passed for check in status.assessment.checks
    )


def test_fetch_prefers_a_same_day_imd_grid_even_for_live(tmp_path, verifier, rag):
    graph, source, _, _, _ = build_graph(tmp_path, verifier, rag)
    plan = parse_query(WeatherRequest(region="Kerala"), DISTRICTS, {}, NOW, ZONE)
    archive = ArchiveWeather.__new__(ArchiveWeather)
    saved = source.fetch(plan, NOW).model_copy(update={"source": "IMD_ARCHIVE", "historical": True})
    archive.archived = lambda *_: saved
    assert not archive.fetch(plan, NOW).historical
    assert archive.fetch(plan.model_copy(update={"explicit_date": True}), NOW).historical


def test_live_points_are_shared_across_cards_and_roll_to_the_new_day(tmp_path, monkeypatch):
    settings = load_agent_settings(ROOT / "configs/agents.yaml")
    (tmp_path / "manifest.json").write_text('{"years":[2000,2020]}')
    source = ArchiveWeather(settings, tmp_path, tmp_path)
    a, b = "kerala/wayanad", "kerala/kannur"
    source._geo = {
        key: District(key, "Kerala", key.split("/")[1], box(75, 10, 76, 11)) for key in (a, b)
    }
    source._neighbors = {a: [b], b: [a]}
    calls = []

    def feed(districts, start, end, config):
        calls.append((end, {item.id for item in districts}))
        dates = pd.date_range(start, end)
        frames = [
            pd.DataFrame(
                {
                    "date": dates,
                    "district_id": item.id,
                    "district": item.name,
                    "state": item.state,
                    "rain": 5.0,
                    "tmax": 30.0,
                    "tmin": 20.0,
                }
            )
            for item in districts
        ]
        return frames, "fixture"

    monkeypatch.setattr("monsoon.agents.weather.fetch_open_meteo", feed)
    plan = parse_query(WeatherRequest(region="Wayanad"), DISTRICTS, {}, NOW, ZONE)
    first = source.fetch(plan, NOW)
    assert first.source == "OPEN_METEO_PROVISIONAL" and first.rows[-1].date == ISSUE
    assert first.rows[-1].features["neighbor_rain_mean_mm"] == 5.0
    both = source.fetch(plan.model_copy(update={"region": "kerala", "districts": [a, b]}), NOW)
    assert {row.district_id for row in both.rows} == {a, b}
    assert calls == [(ISSUE, {a, b})]
    next_issue = ISSUE + timedelta(days=1)
    newer = source.fetch(
        plan.model_copy(update={"issue_date": next_issue}), NOW + timedelta(days=1)
    )
    assert newer.rows[-1].date == next_issue and calls[-1] == (next_issue, {a, b})


def test_open_meteo_validates_units_and_keeps_only_requested_dates(monkeypatch):
    settings = load_agent_settings(ROOT / "configs/agents.yaml")
    district = District("kerala/test", "Kerala", "Test", box(75, 10, 76, 11))
    payload = {
        "latitude": 10.5,
        "longitude": 75.5,
        "daily_units": {
            "precipitation_sum": "mm",
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
        },
        "daily": {
            "time": [ISSUE.isoformat()],
            "precipitation_sum": [10],
            "temperature_2m_max": [30],
            "temperature_2m_min": [20],
        },
    }
    seen = {}

    class Response:
        content = b"fixture"

        def json(self):
            return payload

        def raise_for_status(self):
            pass

    def get(url, **options):
        seen.update(options)
        return Response()

    monkeypatch.setattr("monsoon.agents.weather.requests.get", get)
    frames, digest = fetch_open_meteo([district], ISSUE, ISSUE, settings)
    assert digest == hashlib.sha256(b"fixture").hexdigest()
    assert frames[0]["rain"].tolist() == [10]
    assert seen["params"]["end_date"] == ISSUE.isoformat()
    assert seen["timeout"][1] == settings.open_meteo.timeout_seconds
    payload["daily_units"]["precipitation_sum"] = "in"
    with pytest.raises(WeatherUnavailable, match="validated"):
        fetch_open_meteo([district], ISSUE, ISSUE, settings)


def test_advisory_preview_does_not_bypass_verifier(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("MONSOON_LLM_PROVIDER", "template")
    monkeypatch.setattr(
        "monsoon.rag.cli.open_guidance_store",
        lambda *args: FixtureStore("Sow the field now."),
    )
    bundle = tmp_path / "evidence.json"
    bundle.write_text(evidence().model_dump_json(), encoding="utf-8")
    preview_cli(
        "advisory",
        ["--region", "kerala/wayanad", "--persona", "farmer", "--evidence", str(bundle)],
    )
    result = json.loads(capsys.readouterr().out)["advisory"]
    assert "Forecast confidence is low" in result["headline"]
    assert not result["recommendations"] and not result["facts"]
