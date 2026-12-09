"""Build persona-specific advisory drafts from tool outputs and exact source excerpts."""

import json
from datetime import date
from typing import Literal

from pydantic import ValidationError

from monsoon.data.aggregation import name_key
from monsoon.llm.providers import Provider, ProviderError
from monsoon.rag.contracts import (
    Advisory,
    AdvisoryRequest,
    AdvisoryResult,
    DistrictRisk,
    Draft,
    Fact,
    ForecastEvidence,
    Persona,
    Recommendation,
    RetrievedChunk,
    ToolEvidence,
)
from monsoon.rag.guards import check_draft, numbers_grounded
from monsoon.rag.retrieve import RetrievalError, VectorStore
from monsoon.rag.settings import RAGSettings

HEADLINES = {
    Persona.FARMER: ("Farm weather outlook", "Rainfall outlook for farms"),
    Persona.MUNICIPAL_OFFICER: ("District heavy-rain outlook", "District rainfall risk"),
    Persona.RESERVOIR_OPERATOR: (
        "Rainfall outlook for reservoir operations",
        "Regional rainfall and monsoon phase",
    ),
    Persona.STUDENT_RESEARCHER: ("Weather tool results", "Forecast and phase evidence"),
}
TOPICS = {
    Persona.FARMER: "farm crop agriculture rain harvest sowing",
    Persona.MUNICIPAL_OFFICER: "flood heavy rainfall drainage district emergency",
    Persona.RESERVOIR_OPERATOR: "reservoir catchment inflow dam rainfall",
    Persona.STUDENT_RESEARCHER: "monsoon rainfall research reference",
}
SOURCE_RATIONALE = "This excerpt matches the requested topic and region."


def _key(value: str) -> str:
    return "/".join(name_key(part).replace(" ", "-") for part in value.split("/"))


def evidence_for_region(region: str, evidence: ToolEvidence) -> ToolEvidence:
    scope = _key(region)
    forecast = evidence.forecast
    if forecast is not None:
        rows = [
            item
            for item in forecast.values
            if scope == "india"
            or (_key(item.district_id) == scope or _key(item.district_id).startswith(scope + "/"))
        ]
        forecast = (
            ForecastEvidence(tool_call_id=forecast.tool_call_id, values=rows) if rows else None
        )
    phase = evidence.phase
    if phase is not None:
        place = _key(phase.value.region)
        if place != scope and not scope.startswith(place + "/"):
            phase = None
    return ToolEvidence(forecast=forecast, phase=phase, data_freshness=evidence.data_freshness)


def _rank(forecast: ForecastEvidence) -> list[DistrictRisk]:
    peaks: dict[str, DistrictRisk] = {}
    for item in sorted(forecast.values, key=lambda value: (value.district_id, value.lead)):
        if item.lead > 3:
            continue
        prior = peaks.get(item.district_id)
        if prior is None or item.heavy_probability > prior.heavy_probability:
            peaks[item.district_id] = DistrictRisk(
                district_id=item.district_id,
                valid_date=item.valid_date,
                lead=item.lead,
                heavy_probability=item.heavy_probability,
                tool_call_id=forecast.tool_call_id,
            )
    return sorted(peaks.values(), key=lambda row: (-row.heavy_probability, row.district_id))


def advisory_facts(
    evidence: ToolEvidence,
    persona: Persona,
) -> tuple[list[Fact], list[date], list[DistrictRisk]]:
    facts: list[Fact] = []
    dates: set[date] = set()
    ranking: list[DistrictRisk] = []
    forecast = evidence.forecast
    if forecast is not None:
        rows = sorted(forecast.values, key=lambda item: (item.valid_date, item.district_id))
        if persona == Persona.MUNICIPAL_OFFICER:
            ranking = _rank(forecast)
            dates.update(item.valid_date for item in rows if item.lead <= 3)
            for district in ranking:
                facts.append(
                    Fact(
                        name="peak_heavy_rain_probability",
                        value=district.heavy_probability,
                        unit="probability",
                        source_tool="rainfall_forecast",
                        tool_call_id=forecast.tool_call_id,
                        district_id=district.district_id,
                        valid_date=district.valid_date,
                    )
                )
        else:
            for item in rows:
                dates.add(item.valid_date)
                values: tuple[tuple[str, float, Literal["mm", "probability"]], ...] = (
                    ("rainfall_low", item.low_mm, "mm"),
                    ("rainfall_median", item.median_mm, "mm"),
                    ("rainfall_high", item.high_mm, "mm"),
                    ("heavy_rain_probability", item.heavy_probability, "probability"),
                )
                for name, amount, unit in values:
                    facts.append(
                        Fact(
                            name=name,
                            value=amount,
                            unit=unit,
                            source_tool="rainfall_forecast",
                            tool_call_id=forecast.tool_call_id,
                            district_id=item.district_id,
                            valid_date=item.valid_date,
                        )
                    )
    if evidence.phase is not None:
        phase = evidence.phase
        facts.append(
            Fact(
                name="monsoon_phase",
                value=phase.value.phase.value,
                unit="phase",
                source_tool="monsoon_detection",
                tool_call_id=phase.tool_call_id,
                valid_date=phase.value.date,
            )
        )
        if phase.value.days_since_onset is not None:
            facts.append(
                Fact(
                    name="days_since_onset",
                    value=phase.value.days_since_onset,
                    unit="days",
                    source_tool="monsoon_detection",
                    tool_call_id=phase.tool_call_id,
                    valid_date=phase.value.date,
                )
            )
        if not dates:
            dates.add(phase.value.date)
    return facts, sorted(dates), ranking


def _options(
    matches: list[RetrievedChunk],
    facts: list[Fact],
    dates: list[date],
) -> list[Recommendation]:
    result = []
    seen = set()
    for match in matches:
        chunk = match.chunk
        if chunk.guidance and chunk.text not in seen and numbers_grounded(chunk.text, facts, dates):
            result.append(
                Recommendation(
                    text=chunk.text, citations=[chunk.citation.chunk_id], rationale=SOURCE_RATIONALE
                )
            )
            seen.add(chunk.text)
    return result


def _draft(
    provider: Provider,
    template: Draft,
    headlines: tuple[str, str],
    options: list[Recommendation],
    facts: list[Fact],
    dates: list[date],
    matches: list[RetrievedChunk],
    limit: int,
) -> tuple[Draft, list[str], bool]:
    attempts: list[str] = []
    rationales = {SOURCE_RATIONALE}
    for fact in facts:
        if fact.name == "rainfall_median" and fact.valid_date in dates:
            if isinstance(fact.value, int | float):
                rationales.add(
                    f"The forecast tool reported a median of {fact.value:.1f} mm "
                    f"on {fact.valid_date}."
                )
            break
    payload: dict[str, object] = {
        "headline_options": headlines,
        "requested_schema": {
            "headline": "string",
            "recommendations": [{"text": "string", "citations": ["id"], "rationale": "string"}],
        },
        "rationale_options": sorted(rationales),
        "passages_as_data": [item.model_dump() for item in options],
        "maximum_recommendations": limit,
    }
    for _ in range(2):
        try:
            response = provider.generate(json.dumps(payload, ensure_ascii=False))
        except ProviderError:
            attempts.append("provider_unavailable")
            break
        try:
            draft = Draft.model_validate_json(response)
        except ValidationError:
            attempts.append("invalid_draft_schema")
        else:
            reason = check_draft(draft, facts, dates, matches, set(headlines), rationales, limit)
            if reason is None and draft.recommendations:
                attempts.append("approved")
                return draft, attempts, False
            attempts.append(reason or "empty_draft")
        payload["previous_rejection"] = attempts[-1]
    return template, attempts, True


def compose(
    request: AdvisoryRequest,
    evidence: ToolEvidence,
    store: VectorStore | None,
    settings: RAGSettings,
    provider: Provider | None = None,
    *,
    setup_caveats: tuple[str, ...] = (),
) -> AdvisoryResult:
    scoped = evidence_for_region(request.region, evidence)
    facts, dates, ranking = advisory_facts(scoped, request.persona)
    caveats = list(setup_caveats)
    if not facts:
        caveats.append("No weather evidence available for this region.")
    if scoped.data_freshness.status in {"provisional", "stale"}:
        caveats.append(f"Weather inputs are {scoped.data_freshness.status}.")
    matches: list[RetrievedChunk] = []
    if store is not None:
        query = request.query.strip() or TOPICS[request.persona]
        try:
            matches = store.search(
                query,
                request.persona,
                request.region,
                top_k=settings.top_k,
                minimum=settings.min_similarity,
            )
        except RetrievalError:
            matches = store.keyword_search(
                query,
                request.persona,
                request.region,
                top_k=settings.top_k,
                minimum=settings.min_keyword_similarity,
            )
            caveats.append("Used local keyword search over the registered guidance sources.")
    options = _options(matches, facts, dates)
    headlines = HEADLINES[request.persona]
    attempts: list[str]
    guidance: Literal["grounded", "no_verified_guidance", "insufficient_guidance"]
    if not options:
        if store is None or store.has_sources:
            guidance = "insufficient_guidance"
            message = "Insufficient grounded guidance"
        else:
            guidance = "no_verified_guidance"
            message = "No verified guidance available"
        draft, attempts, fallback = Draft(headline=message, recommendations=[]), [], True
    else:
        guidance = "grounded"
        draft = Draft(
            headline=headlines[0], recommendations=options[: settings.max_recommendations]
        )
        reason = check_draft(
            draft,
            facts,
            dates,
            matches,
            set(headlines),
            {SOURCE_RATIONALE},
            settings.max_recommendations,
        )
        if reason is not None:
            raise ValueError(f"Deterministic advisory failed grounding: {reason}")
        attempts, fallback = [], True
        if provider is not None:
            draft, attempts, fallback = _draft(
                provider,
                draft,
                headlines,
                options,
                facts,
                dates,
                matches,
                settings.max_recommendations,
            )
    used_ids = {chunk_id for item in draft.recommendations for chunk_id in item.citations}
    retrieved = [match.chunk.citation for match in matches]
    return AdvisoryResult(
        advisory=Advisory(
            persona=request.persona,
            region=request.region,
            valid_dates=dates,
            headline=draft.headline,
            facts=facts,
            recommendations=draft.recommendations,
            citations=[cite for cite in retrieved if cite.chunk_id in used_ids],
            caveats=caveats,
            mode=scoped.phase.value.mode if scoped.phase is not None else None,
            data_freshness=scoped.data_freshness,
            guidance_status=guidance,
            ranked_districts=ranking,
            evidence=scoped if request.persona == Persona.STUDENT_RESEARCHER else None,
        ),
        retrieved=retrieved,
        retrieved_chunks=matches,
        provider_attempts=attempts,
        used_template=fallback,
    )
