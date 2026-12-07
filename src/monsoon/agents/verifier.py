"""Independent checks on forecast, phase and sourced advisory evidence."""

import re
from collections.abc import Iterable
from datetime import datetime

from monsoon.agents.settings import VerifierSettings
from monsoon.agents.state import AgentName, Assessment, Check, Failure, ModelQuality
from monsoon.detection.rules import Phase
from monsoon.prediction.runtime import ForecastDay
from monsoon.rag.advisory import HEADLINES, advisory_facts, evidence_for_region
from monsoon.rag.contracts import AdvisoryRequest, AdvisoryResult, ToolEvidence
from monsoon.rag.guards import citation_grounded, numbers_grounded

SOWING = re.compile(
    r"\b(?:sow|plant seeds|start irrigation|begin irrigation|initiate irrigation)\b"
)
NEGATION = re.compile(r"\b(?:do not|don't|avoid|delay|postpone|defer|never|stop|suspend)\s+")
DRY = re.compile(r"\b(?:dry weather (?:is )?expected|will be dry|no rain (?:is )?expected)\b")
WET = re.compile(r"\b(?:heavy rain(?:fall)? (?:is )?expected|heavy rain(?:fall)? will occur)\b")


def _check(name: str, failed: bool, reason: str, agent: AgentName | None = None) -> Check:
    return Check(
        name=name,
        passed=not failed,
        reason=reason if failed else "Clear",
        severity="error" if failed and agent else "warning" if failed else "info",
        retry_agent=agent if failed else None,
    )


def short_forecasts(evidence: ToolEvidence, config: VerifierSettings) -> list[ForecastDay]:
    return [
        value
        for value in (evidence.forecast.values if evidence.forecast else [])
        if value.lead <= config.alert_leads
    ]


def check_break(evidence: ToolEvidence, config: VerifierSettings) -> Check:
    phase = evidence.phase.value if evidence.phase else None
    conflict = (
        phase is not None
        and phase.phase == Phase.BREAK
        and any(
            item.heavy_probability >= config.heavy_probability
            for item in short_forecasts(evidence, config)
        )
    )
    return _check(
        "heavy_rain_during_break",
        conflict,
        "Heavy-rain alert threshold is met during a detected break.",
        "prediction",
    )


def _advice_text(decision: AdvisoryResult) -> list[str]:
    return [item.text.casefold() for item in decision.advisory.recommendations]


def check_sowing(
    evidence: ToolEvidence,
    decision: AdvisoryResult,
    config: VerifierSettings,
) -> Check:
    action = False
    for text in _advice_text(decision):
        for clause in re.split(r"[.;!,]|\bbut\b", text):
            match = SOWING.search(clause)
            if match and not NEGATION.search(clause[: match.start()]):
                action = True
    heavy = any(
        row.heavy_probability >= config.heavy_probability
        for row in short_forecasts(evidence, config)
    )
    return _check(
        "sowing_or_irrigation_during_heavy_rain",
        action and heavy,
        "Advice to sow or start irrigation conflicts with the rain alert.",
        "decision",
    )


def check_direction(
    evidence: ToolEvidence,
    decision: AdvisoryResult,
    config: VerifierSettings,
) -> Check:
    forecasts = short_forecasts(evidence, config)
    heavy = any(row.heavy_probability >= config.heavy_probability for row in forecasts)
    dry = bool(forecasts) and all(
        row.high_mm <= config.dry_high_mm and row.heavy_probability < config.heavy_probability
        for row in forecasts
    )
    text = _advice_text(decision)
    conflict = (
        heavy
        and any(DRY.search(item) for item in text)
        or dry
        and any(WET.search(item) for item in text)
    )
    return _check(
        "advice_forecast_direction",
        conflict,
        "The advice describes conditions that conflict with the forecast.",
        "decision",
    )


def check_phase(evidence: ToolEvidence, config: VerifierSettings) -> Check:
    phase = evidence.phase.value if evidence.phase else None
    disagreement = bool(
        phase
        and phase.disagreement
        and (phase.classifier_probability or 0) >= config.strong_disagreement
    )
    return _check(
        "phase_model_disagreement",
        disagreement,
        "The classifier strongly disagrees with the rainfall rules.",
    )


def age_hours(evidence: ToolEvidence, reference: datetime) -> float | None:
    observed_at = evidence.data_freshness.observed_at
    if observed_at is None or observed_at.utcoffset() is None:
        return None
    return max(0.0, (reference - observed_at).total_seconds() / 3600)


def check_freshness(
    evidence: ToolEvidence,
    reference: datetime,
    config: VerifierSettings,
) -> Check:
    freshness = evidence.data_freshness.status
    age = age_hours(evidence, reference)
    stale = freshness == "stale" or (age is not None and age > config.stale_after_hours)
    provisional = freshness == "provisional"
    beyond = provisional and age is not None and age > config.provisional_after_hours
    if stale:
        reason = "The run uses a stale snapshot. Check its observation timestamp."
    elif beyond:
        reason = "The provisional weather data is older than the configured limit."
    elif provisional:
        reason = "The forecast uses provisional weather data."
    else:
        reason = "The observation timestamp is unavailable."
    return _check("data_freshness", stale or provisional or age is None, reason)


def check_width(evidence: ToolEvidence, config: VerifierSettings) -> Check:
    forecasts = evidence.forecast.values if evidence.forecast else []
    wide = any(
        (row.high_mm - row.low_mm) / max(config.interval_floor_mm, row.median_mm)
        > config.max_interval_ratio
        for row in forecasts
    )
    return _check(
        "forecast_interval_width",
        wide,
        "Some forecast intervals are wide relative to their medians.",
    )


def check_numbers(
    request: AdvisoryRequest,
    evidence: ToolEvidence,
    result: AdvisoryResult,
) -> Check:
    scoped = evidence_for_region(request.region, evidence)
    facts, dates, ranking = advisory_facts(scoped, request.persona)
    advisory = result.advisory
    narrative = [advisory.headline]
    for item in advisory.recommendations:
        narrative.extend([item.text, item.rationale])
    allowed = {
        *HEADLINES[request.persona],
        "No verified guidance available",
        "Insufficient grounded guidance",
    }
    grounded = (
        advisory.headline in allowed
        and advisory.region == request.region
        and advisory.persona == request.persona
        and advisory.facts == facts
        and advisory.valid_dates == dates
        and advisory.ranked_districts == ranking
        and advisory.evidence == (scoped if request.persona == "student_researcher" else None)
        and advisory.data_freshness == scoped.data_freshness
        and advisory.mode == (scoped.phase.value.mode if scoped.phase else None)
        and advisory.confidence is None
        and all(numbers_grounded(text, facts, dates) for text in narrative)
    )
    return _check(
        "grounded_numbers",
        not grounded,
        "Advisory facts or amounts differ from the weather tools.",
        "decision",
    )


def check_citations(result: AdvisoryResult) -> Check:
    advisory = result.advisory
    matches = result.retrieved_chunks
    known = {match.chunk.citation.chunk_id: match.chunk.citation for match in matches}
    used = {cid for item in advisory.recommendations for cid in item.citations}
    supplied = {citation.chunk_id: citation for citation in advisory.citations}
    grounded = (
        used == set(supplied)
        and len(supplied) == len(advisory.citations)
        and all(known.get(cid) == item for cid, item in supplied.items())
        and all(citation_grounded(item, matches) for item in advisory.recommendations)
    )
    return _check(
        "grounded_citations",
        not grounded,
        "A recommendation or its citation is unsupported in this run.",
        "decision",
    )


def _mean(values: Iterable[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def _bounded(value: float) -> float:
    return max(0.0, min(1.0, value))


def assess(
    evidence: ToolEvidence,
    request: AdvisoryRequest | None,
    decision: AdvisoryResult | None,
    quality: list[ModelQuality],
    reference: datetime,
    config: VerifierSettings,
    failure: Failure | None = None,
) -> Assessment:
    checks = []
    if failure is not None:
        checks.append(
            Check(
                name=failure.code,
                passed=False,
                severity="error",
                reason=failure.reason,
                retry_agent=failure.agent if failure.retryable else None,
            )
        )
    checks.extend(
        [
            check_break(evidence, config),
            check_phase(evidence, config),
            check_freshness(evidence, reference, config),
            check_width(evidence, config),
        ]
    )
    if decision is not None and request is not None:
        checks.extend(
            [
                check_sowing(evidence, decision, config),
                check_direction(evidence, decision, config),
                check_numbers(request, evidence, decision),
                check_citations(decision),
            ]
        )
    phase = evidence.phase.value if evidence.phase else None
    raw_skill = _mean(item.skill for item in quality)
    coverage = _mean(
        (
            _bounded(1 - abs(item.coverage - config.nominal_coverage) / config.nominal_coverage)
            if item.coverage is not None
            else None
        )
        for item in quality
    )
    status = evidence.data_freshness.status
    age = age_hours(evidence, reference)
    freshness = {"current": 1.0, "provisional": 0.65, "stale": 0.25, "unavailable": None}[status]
    if age is not None and age > config.stale_after_hours:
        freshness = 0.25
    elif status == "provisional" and age is not None and age > config.provisional_after_hours:
        freshness = 0.4
    cited = decision.advisory.citations if decision else []
    cited_ids = {item.chunk_id for item in cited}
    retrieval = _mean(
        _bounded(match.similarity)
        for match in (decision.retrieved_chunks if decision else [])
        if match.chunk.citation.chunk_id in cited_ids
    )
    components = {
        "freshness": freshness,
        "skill": _bounded((1 + raw_skill) / 2) if raw_skill is not None else None,
        "interval_calibration": coverage,
        "phase_agreement": (
            phase.confidence * (0.5 if not check_phase(evidence, config).passed else 1)
            if phase
            else None
        ),
        "retrieval": retrieval,
    }
    weights = config.weights.model_dump()
    available = [(value, weights[key]) for key, value in components.items() if value is not None]
    has_weather = evidence.phase is not None or evidence.forecast is not None
    confidence = (
        sum(value * weight for value, weight in available) / sum(w for _, w in available)
        if available and has_weather
        else None
    )
    if confidence is not None and not check_width(evidence, config).passed:
        confidence *= 0.8
    return Assessment(checks=checks, confidence=confidence, components=components)
