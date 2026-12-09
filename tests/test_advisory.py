"""Phase 4 retrieval and grounding tests with temporary, synthetic passages."""

import json
import os
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml

from monsoon import __main__
from monsoon.detection.rules import Mode, Phase, PhaseResult
from monsoon.llm.providers import ChatProvider, ProviderError, from_environment
from monsoon.prediction.runtime import ForecastDay
from monsoon.rag.advisory import SOURCE_RATIONALE, compose
from monsoon.rag.contracts import (
    AdvisoryRequest,
    Fact,
    ForecastEvidence,
    Freshness,
    Persona,
    PhaseEvidence,
    ToolEvidence,
)
from monsoon.rag.guards import numbers_grounded
from monsoon.rag.ingest import load_chunks
from monsoon.rag.retrieve import (
    LocalEncoder,
    RetrievalError,
    build_index,
    load_index,
    open_guidance_store,
)
from monsoon.rag.settings import load_rag_settings

ROOT = Path(__file__).resolve().parents[1]
PASSAGE = "Inspect the orchard drainage when heavy rainfall is forecast."
QUESTION = "What preparation helps with orchard drainage and forecast rain?"


class FixtureEncoder:
    identity = "fixture-encoder"

    def encode(self, texts):
        return np.array(
            [[1, 0] if "orchard" in t.lower() else [0, 1] for t in texts], dtype=np.float32
        )


@pytest.fixture
def settings(tmp_path):
    config = load_rag_settings(ROOT / "configs" / "rag.yaml")
    config.root = tmp_path / "knowledge_base"
    config.index = tmp_path / "vectors.npz"
    config.cache = ROOT / config.cache
    config.root.mkdir()
    return config


def record(doc_id, file, *, region="kerala", personas=None):
    return {
        "doc_id": doc_id,
        "title": "Test fixture handbook",
        "publisher": "Synthetic test publisher",
        "url": "https://example.invalid/fixture",
        "accessed_on": "2025-08-01",
        "licence_note": "Synthetic test content only",
        "file": file,
        "status": "verified",
        "personas": personas or ["farmer"],
        "regions": [region],
        "topics": ["orchard"],
        "guidance_sections": ["Reviewed guidance"],
    }


@pytest.fixture
def corpus(settings):
    first = settings.root / "orchard.md"
    first.write_text(
        f"# Orchard\n<!-- page: 4 -->\n## Reviewed guidance\n\n{PASSAGE}\n", encoding="utf-8"
    )
    (settings.root / "other.txt").write_text(
        "## Reviewed guidance\n\nExample about orchard conditions in another region.\n",
        encoding="utf-8",
    )
    (settings.root / "sources.yaml").write_text(
        yaml.safe_dump(
            {
                "sources": [
                    record("orchard", "orchard.md"),
                    record("other", "other.txt", region="karnataka"),
                ]
            }
        ),
        encoding="utf-8",
    )
    assert build_index(settings, FixtureEncoder()) == 2
    return load_index(settings, FixtureEncoder())


def day(district, lead, probability, median=12.34):
    issue = date(2025, 8, 1)
    return ForecastDay(
        district_id=district,
        issue_date=issue,
        valid_date=issue + timedelta(days=lead),
        lead=lead,
        model="fixture",
        point_mm=median,
        low_mm=2,
        median_mm=median,
        high_mm=40,
        heavy_probability=probability,
        median_category="below_heavy",
    )


@pytest.fixture
def evidence():
    phase = PhaseResult(
        region="kerala",
        date=date(2025, 8, 1),
        phase=Phase.ACTIVE,
        rule_phase=Phase.ACTIVE,
        mode=Mode.RAINFALL_ONLY,
        criteria=[],
        confidence=0.8,
        caveats=[],
        onset_date=date(2025, 7, 22),
        days_since_onset=10,
    )
    return ToolEvidence(
        forecast=ForecastEvidence(
            tool_call_id="weather-fixture",
            values=[
                day("kerala/wayanad", 1, 0.4),
                day("kerala/wayanad", 4, 0.9),
                day("kerala/kannur", 2, 0.55),
                day("karnataka/mysuru", 1, 0.8),
            ],
        ),
        phase=PhaseEvidence(tool_call_id="phase-fixture", value=phase),
        data_freshness=Freshness(status="stale"),
    )


def test_faiss_stable_chunk_ids_scope_relevance_and_stale_index(settings, corpus):
    query = corpus.search(QUESTION, Persona.FARMER, "kerala/wayanad", top_k=5, minimum=0.4)
    assert len(query) == 1
    cited = query[0].chunk.citation
    assert cited.doc_id == "orchard" and cited.page == 4
    assert cited.section == "Orchard > Reviewed guidance"
    assert not corpus.search("unrelated words", Persona.FARMER, "kerala", top_k=5, minimum=0.4)
    assert not corpus.search(QUESTION, Persona.MUNICIPAL_OFFICER, "kerala", top_k=5, minimum=0.4)
    assert build_index(settings, FixtureEncoder()) == 2
    again = load_index(settings, FixtureEncoder())
    assert again.chunks[0].citation.chunk_id == cited.chunk_id
    (settings.root / "orchard.md").write_text("Original source changed.", encoding="utf-8")
    with pytest.raises(RetrievalError, match="Sources changed"):
        load_index(settings, FixtureEncoder())


def test_offline_keyword_fallback_only_cites_scoped_reviewed_passages(settings, corpus, evidence):
    settings.index.unlink()
    store = open_guidance_store(settings, FixtureEncoder())
    query = AdvisoryRequest(region="kerala/wayanad", persona=Persona.FARMER, query=QUESTION)
    result = compose(query, evidence, store, settings)
    assert result.advisory.recommendations[0].text == PASSAGE
    assert [c.doc_id for c in result.advisory.citations] == ["orchard"]
    assert any("keyword search" in c for c in result.advisory.caveats)
    for change in ({"query": "unrelated galaxies"}, {"persona": Persona.MUNICIPAL_OFFICER}):
        unsupported = compose(query.model_copy(update=change), evidence, store, settings)
        assert not unsupported.advisory.recommendations


def test_template_file_cannot_be_indexed_as_verified(settings):
    target = settings.root / "TEMPLATE_fake.md"
    target.write_text("Unused fixture.", encoding="utf-8")
    registry = {"sources": [record("fake", target.name)]}
    (settings.root / "sources.yaml").write_text(yaml.safe_dump(registry), encoding="utf-8")
    with pytest.raises(ValueError, match="Template files"):
        load_chunks(settings.root, 800)


@pytest.mark.parametrize(
    "message,expected",
    [
        ("Rainfall of 1.234 cm on 2 August 2025.", True),
        ("Rainfall of 12.3 mm per day, with 40% heavy rain probability.", True),
        ("Rainfall of 2–40 mm on Aug 2, 2025.", True),
        ("Rainfall of 99 mm.", False),
        ("Rainfall of 40%.", True),
        ("Rainfall of 12.34%.", False),
        ("Rainfall of 12.34 mm on 2025-08-03.", False),
        ("Rainfall of twelve mm.", False),
        ("Rainfall of １２３ mm.", False),
        ("Rainfall of 12.34", False),
    ],
)
def test_numeric_guard_with_units_and_dates(message, expected):
    facts = [
        Fact(
            name="median", value=12.34, unit="mm", source_tool="rainfall_forecast", tool_call_id="f"
        ),
        Fact(name="low", value=2, unit="mm", source_tool="rainfall_forecast", tool_call_id="f"),
        Fact(name="high", value=40, unit="mm", source_tool="rainfall_forecast", tool_call_id="f"),
        Fact(
            name="probability",
            value=0.4,
            unit="probability",
            source_tool="rainfall_forecast",
            tool_call_id="f",
        ),
    ]
    assert numbers_grounded(message, facts, [date(2025, 8, 2)]) is expected


class FakeProvider:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(json.loads(prompt))
        response = next(self.responses)
        if isinstance(response, ProviderError):
            raise response
        return response


def draft(
    chunk_id, text=PASSAGE, *, headline="Rainfall outlook for farms", rationale=SOURCE_RATIONALE
):
    return json.dumps(
        {
            "headline": headline,
            "recommendations": [{"text": text, "citations": [chunk_id], "rationale": rationale}],
        }
    )


def test_invented_amount_and_misattributed_passage_fall_back(settings, corpus, evidence):
    request = AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query=QUESTION)
    chunk_id = corpus.chunks[0].citation.chunk_id
    provider = FakeProvider(
        [
            draft(chunk_id, headline="Rainfall could reach 999 mm"),
            draft(chunk_id, "Apply the chemical regardless of forecast."),
        ]
    )
    result = compose(request, evidence, corpus, settings, provider)
    assert result.used_template
    assert result.provider_attempts == ["number_not_grounded", "citation_not_grounded"]
    assert provider.prompts[1]["previous_rejection"] == "number_not_grounded"
    assert result.advisory.recommendations[0].text == PASSAGE
    assert result.advisory.citations[0].chunk_id == chunk_id
    assert all(f.district_id in {None, "kerala/wayanad"} for f in result.advisory.facts)


def test_valid_regeneration_can_select_grounded_words(settings, corpus, evidence):
    request = AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query=QUESTION)
    cid = corpus.chunks[0].citation.chunk_id
    provider = FakeProvider(
        [
            "not JSON",
            draft(cid, rationale="The forecast tool reported a median of 12.3 mm on 2025-08-02."),
        ]
    )
    result = compose(request, evidence, corpus, settings, provider)
    assert not result.used_template
    assert result.provider_attempts == ["invalid_draft_schema", "approved"]
    assert result.advisory.recommendations[0].citations == [cid]
    assert result.advisory.mode == Mode.RAINFALL_ONLY


def test_provider_timeout_and_empty_sources_are_safe(settings, corpus, evidence):
    request = AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query=QUESTION)
    provider = FakeProvider([ProviderError("timeout")])
    assert compose(request, evidence, corpus, settings, provider).provider_attempts == [
        "provider_unavailable"
    ]
    empty_root = settings.index.parent / "empty_kb"
    empty_root.mkdir(exist_ok=True)
    (empty_root / "sources.yaml").write_text("sources: []\n", encoding="utf-8")
    settings.root = empty_root
    store = load_index(settings, FixtureEncoder())
    result = compose(request, evidence, store, settings, provider)
    assert result.advisory.headline == "No verified guidance available"
    assert result.advisory.recommendations == []
    assert result.advisory.facts
    assert len(provider.prompts) == 1


def test_http_rejection_records_status_and_retains_cited_template(
    settings, corpus, evidence, monkeypatch
):
    class Rejected:
        status_code = 401

    monkeypatch.setattr("monsoon.llm.providers.requests.post", lambda *args, **kwargs: Rejected())
    request = AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query=QUESTION)
    provider = ChatProvider("api", "https://example.invalid/v1", "fixture", "test-only")
    result = compose(request, evidence, corpus, settings, provider)
    assert result.provider_attempts == ["provider_http_401"]
    assert result.used_template and result.advisory.citations


def test_persona_responses_use_provided_evidence(settings, corpus, evidence):
    def response(persona):
        request = AdvisoryRequest(persona=persona, region="kerala")
        return compose(request, evidence, corpus, settings).advisory

    officer = response(Persona.MUNICIPAL_OFFICER)
    assert [row.district_id for row in officer.ranked_districts] == [
        "kerala/kannur",
        "kerala/wayanad",
    ]
    assert [row.heavy_probability for row in officer.ranked_districts] == [0.55, 0.4]
    assert len(officer.valid_dates) == 2
    assert officer.guidance_status == "insufficient_guidance"
    reservoir = response(Persona.RESERVOIR_OPERATOR)
    assert {"rainfall_low", "rainfall_high", "monsoon_phase"} <= {f.name for f in reservoir.facts}
    researcher = response(Persona.STUDENT_RESEARCHER)
    assert researcher.evidence is not None and researcher.evidence.forecast is not None
    assert len(researcher.evidence.forecast.values) == 3
    assert researcher.data_freshness.status == "stale"


def test_optional_http_adapter_uses_configured_schema(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    class Response:
        status_code = 200

        def json(self):
            return {"message": {"content": "{}"}, "choices": [{"message": {"content": "{}"}}]}

    seen = {}

    def post(url, **arguments):
        seen["url"] = url
        seen.update(arguments)
        return Response()

    monkeypatch.setenv("MONSOON_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("MONSOON_LLM_MODEL", "fixture")
    monkeypatch.delenv("MONSOON_LLM_URL", raising=False)
    monkeypatch.setattr("monsoon.llm.providers.requests.post", post)
    adapter = from_environment()
    assert isinstance(adapter, ChatProvider) and adapter.generate("{}") == "{}"
    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    assert seen["json"]["format"] == "json" and not seen["allow_redirects"]
    monkeypatch.setenv("MONSOON_LLM_PROVIDER", "api")
    monkeypatch.delenv("MONSOON_LLM_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="API_KEY"):
        from_environment()
    monkeypatch.setenv("MONSOON_LLM_API_KEY", "fixture-only")
    monkeypatch.setenv("MONSOON_LLM_URL", "https://example.invalid/v1")
    adapter = from_environment()
    assert isinstance(adapter, ChatProvider) and adapter.generate("{}") == "{}"
    assert seen["url"] == "https://example.invalid/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer fixture-only"}
    monkeypatch.setenv("MONSOON_LLM_URL", "http://[invalid")
    with pytest.raises(ProviderError, match="Invalid language model"):
        from_environment()


def test_advisory_cli_offline(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("MONSOON_LLM_PROVIDER", "template")
    monkeypatch.setattr(
        "sys.argv", ["monsoon", "advisory", "--persona", "farmer", "--region", "kerala/wayanad"]
    )
    __main__.main()
    result = json.loads(capsys.readouterr().out)
    assert result["advisory"]["persona"] == "farmer"
    assert result["advisory"]["region"] == "kerala/wayanad"
    assert result["advisory"]["guidance_status"] == "grounded"
    assert result["advisory"]["recommendations"]
    assert result["advisory"]["citations"]


@pytest.mark.skipif(
    os.getenv("MONSOON_TEST_LOCAL_EMBEDDINGS") != "1",
    reason="Optional smoke check requires the pinned local model cache",
)
def test_pinned_local_encoder_and_faiss(settings, corpus, evidence):
    encoder = LocalEncoder(settings)
    assert build_index(settings, encoder) == 2
    store = load_index(settings, encoder)
    request = AdvisoryRequest(persona=Persona.FARMER, region="kerala/wayanad", query=QUESTION)
    response = compose(request, evidence, store, settings)
    assert response.advisory.recommendations[0].text == PASSAGE
    assert response.advisory.citations[0].publisher == "Synthetic test publisher"
