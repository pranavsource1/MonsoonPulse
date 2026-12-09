"""The LangGraph workflow. Audit is the only exit for weather results."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from monsoon.agents.audit import AuditStore
from monsoon.agents.routing import RouteError, parse_query
from monsoon.agents.settings import VerifierSettings
from monsoon.agents.state import (
    AgentName,
    AgentState,
    AuditRecord,
    Check,
    DailyObservation,
    DistrictInfo,
    Failure,
    Intent,
    ModelQuality,
    Outcome,
    Plan,
    RunResult,
    Snapshot,
    TraceEvent,
    WeatherRequest,
)
from monsoon.agents.verifier import assess
from monsoon.agents.weather import WeatherSource, WeatherUnavailable
from monsoon.prediction.runtime import ForecastDay
from monsoon.rag.contracts import (
    AdvisoryRequest,
    AdvisoryResult,
    ForecastEvidence,
    Freshness,
    PhaseEvidence,
)

LOG = logging.getLogger(__name__)
Predict = Callable[[Snapshot], tuple[list[ForecastDay], list[ModelQuality], str]]
Decide = Callable[[AdvisoryRequest, AgentState, bool], AdvisoryResult]
Route = Literal["data", "detection", "prediction", "decision", "fallback", "audit"]


def _patch(
    state: AgentState, agent: str, details: dict[str, Any], **changes: Any
) -> dict[str, Any]:
    attempt = state.retries + 1
    event = TraceEvent(agent=agent, attempt=attempt, details=details)
    return {"events": [*state.events, event], **changes}


def _failure(
    state: AgentState, agent: AgentName, code: str, message: str, *, retryable: bool = True
) -> dict[str, Any]:
    failure = Failure(agent=agent, code=code, reason=message, retryable=retryable)
    return _patch(state, agent, failure.model_dump(mode="json"), failure=failure)


def _allowed(state: AgentState, agent: AgentName) -> bool:
    return state.plan is not None and (state.failure is None or state.failure.agent == agent)


def _advisory_request(state: AgentState) -> AdvisoryRequest | None:
    if state.plan is not None and state.plan.intent == Intent.ADVISORY:
        return AdvisoryRequest(
            region=state.plan.region, persona=state.request.persona, query=state.request.query
        )
    return None


def _valid_snapshot(plan: Plan, snapshot: Snapshot) -> None:
    if snapshot.region != plan.region or snapshot.issue_date > plan.issue_date:
        raise WeatherUnavailable("Weather coverage does not match the planned scope.")
    if plan.explicit_date and snapshot.issue_date != plan.issue_date:
        raise WeatherUnavailable("Weather data for the explicit issue day is unavailable.")
    keys = {(row.district_id, row.date) for row in snapshot.rows}
    latest = {row.district_id for row in snapshot.rows if row.date == snapshot.issue_date}
    if (
        latest != set(plan.districts)
        or len(keys) != len(snapshot.rows)
        or any(
            row.date > snapshot.issue_date or row.district_id not in latest for row in snapshot.rows
        )
        or snapshot.observed_at.utcoffset() is None
        or snapshot.loaded_at.utcoffset() is None
        or (snapshot.phase is not None and snapshot.phase.date != snapshot.issue_date)
    ):
        raise WeatherUnavailable("The weather snapshot failed the issue-day quality check.")


class WeatherGraph:
    def __init__(
        self,
        districts: list[DistrictInfo],
        aliases: dict[str, str],
        source: WeatherSource,
        predict: Predict,
        decide: Decide,
        audit: AuditStore,
        settings: VerifierSettings,
        zone: ZoneInfo,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.districts = districts
        self.aliases = aliases
        self.source = source
        self.predict = predict
        self.decide = decide
        self.audit_store = audit
        self.settings = settings
        self.zone = zone
        self.clock = clock or (lambda: datetime.now(UTC))
        self.graph = self._compile()

    def _compile(self) -> CompiledStateGraph:
        graph = StateGraph(AgentState)
        graph.add_node("orchestrator", self.orchestrate)
        graph.add_node("data", self.data)
        graph.add_node("detection", self.detection)
        graph.add_node("prediction", self.prediction)
        graph.add_node("decision", self.decision)
        graph.add_node("verifier", self.verify)
        graph.add_node("fallback", self.fallback)
        graph.add_node("audit", self.audit)
        graph.add_edge(START, "orchestrator")
        graph.add_conditional_edges(
            "orchestrator",
            lambda state: "data" if state.plan else "verifier",
            {"data": "data", "verifier": "verifier"},
        )
        graph.add_edge("data", "detection")
        graph.add_conditional_edges(
            "detection",
            lambda state: (
                "prediction"
                if state.plan and state.plan.intent != Intent.STATUS and state.failure is None
                else "decision"
            ),
            {"prediction": "prediction", "decision": "decision"},
        )
        graph.add_edge("prediction", "decision")
        graph.add_edge("decision", "verifier")
        graph.add_conditional_edges(
            "verifier",
            self.route_verification,
            {
                name: name
                for name in ("data", "detection", "prediction", "decision", "fallback", "audit")
            },
        )
        graph.add_edge("fallback", "audit")
        graph.add_edge("audit", END)
        return graph.compile()

    def run(self, request: WeatherRequest) -> RunResult:
        output = self.graph.invoke(
            {"request": request, "run_id": uuid4().hex, "created_at": self.clock()},
            config={"recursion_limit": 24},
        )
        return RunResult.model_validate(output["result"])

    def orchestrate(self, state: AgentState) -> dict[str, Any]:
        try:
            plan = parse_query(
                state.request, self.districts, self.aliases, state.created_at, self.zone
            )
        except RouteError as exc:
            return _failure(state, "orchestrator", "request_unresolved", str(exc), retryable=False)
        return _patch(state, "orchestrator", plan.model_dump(mode="json"), plan=plan)

    def _snapshot(self, plan: Plan, now: datetime) -> Snapshot:
        try:
            snapshot = self.source.fetch(plan, now)
            _valid_snapshot(plan, snapshot)
        except (WeatherUnavailable, OSError, ValueError) as error:
            cached = self.audit_store.snapshot(
                plan.region, plan.issue_date, live_only=not plan.explicit_date
            )
            if plan.explicit_date and cached and cached.issue_date != plan.issue_date:
                cached = None
            if not plan.explicit_date and "/" in plan.region:
                parent = self.audit_store.snapshot(
                    plan.region.split("/")[0], plan.issue_date, live_only=True
                )
                if parent and (cached is None or parent.issue_date > cached.issue_date):
                    rows = [row for row in parent.rows if row.district_id in plan.districts]
                    if any(row.date == parent.issue_date for row in rows):
                        cached = parent.model_copy(update={"region": plan.region, "rows": rows})
            if cached is None:
                raise WeatherUnavailable(
                    "Weather data is unavailable for the requested day. "
                    + (
                        "Choose a date covered by the IMD archive."
                        if plan.explicit_date
                        else "Retry Live or switch to Historical demo for an archived forecast."
                    )
                ) from error
            snapshot = cached.model_copy(
                update={
                    "freshness": "stale",
                    "notes": [
                        *cached.notes,
                        "Primary weather data unavailable. Using the last good snapshot.",
                    ],
                }
            )
            _valid_snapshot(plan, snapshot)
        else:
            self.audit_store.save_snapshot(snapshot)
        return snapshot

    def data(self, state: AgentState) -> dict[str, Any]:
        if state.plan is None:
            return {}
        try:
            snapshot = self._snapshot(state.plan, state.created_at)
        except WeatherUnavailable as exc:
            update = _failure(state, "data", "weather_unavailable", str(exc))
            return {
                **update,
                "snapshot": None,
                "evidence": state.evidence.model_copy(
                    update={
                        "forecast": None,
                        "phase": None,
                        "data_freshness": Freshness(),
                    }
                ),
                "decision": None,
                "quality": [],
            }
        evidence = state.evidence.model_copy(
            update={
                "forecast": None,
                "phase": None,
                "data_freshness": Freshness(
                    status=snapshot.freshness, observed_at=snapshot.observed_at
                ),
            }
        )
        return _patch(
            state,
            "data",
            {
                "snapshot": snapshot.model_dump(mode="json", exclude={"rows", "phase"}),
                "feature_rows": len(snapshot.rows),
            },
            snapshot=snapshot,
            evidence=evidence,
            decision=None,
            quality=[],
            failure=None,
        )

    def detection(self, state: AgentState) -> dict[str, Any]:
        if not _allowed(state, "detection") or state.snapshot is None:
            return {}
        phase = state.snapshot.phase
        if (
            phase is None
            and state.plan
            and state.plan.intent == Intent.STATUS
            and state.snapshot.source != "OPEN_METEO_PROVISIONAL"
        ):
            return _failure(
                state,
                "detection",
                "phase_unavailable",
                "No dated gridded monsoon phase is available for this request.",
            )
        result = (
            PhaseEvidence(tool_call_id=f"{state.run_id}:detection:{state.retries + 1}", value=phase)
            if phase is not None
            else None
        )
        return _patch(
            state,
            "detection",
            {"phase": result.model_dump(mode="json") if result else None},
            evidence=state.evidence.model_copy(update={"phase": result}),
            failure=None,
        )

    def prediction(self, state: AgentState) -> dict[str, Any]:
        if not _allowed(state, "prediction") or state.snapshot is None or state.plan is None:
            return {}
        try:
            values, quality, registry = self.predict(state.snapshot)
            expected = {
                (district, lead) for district in state.plan.districts for lead in range(1, 8)
            }
            if expected != {(item.district_id, item.lead) for item in values} or any(
                item.issue_date != state.snapshot.issue_date for item in values
            ):
                raise ValueError("Forecast rows disagree with the requested issue day or districts")
            result = ForecastEvidence(
                tool_call_id=f"{state.run_id}:prediction:{state.retries + 1}",
                values=values,
            )
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            LOG.warning("Prediction failed in %s (%s)", state.run_id, type(exc).__name__)
            update = _failure(
                state,
                "prediction",
                "forecast_unavailable",
                "The registered model could not produce a complete forecast.",
            )
            return {
                **update,
                "evidence": state.evidence.model_copy(update={"forecast": None}),
                "decision": None,
                "quality": [],
            }
        return _patch(
            state,
            "prediction",
            {
                "model_registry_id": registry,
                "model_ids": sorted({item.model for item in values}),
                "tool_result": result.model_dump(mode="json"),
            },
            evidence=state.evidence.model_copy(update={"forecast": result}),
            quality=quality,
            decision=None,
            failure=None,
        )

    def decision(self, state: AgentState) -> dict[str, Any]:
        request = _advisory_request(state)
        if request is None or not _allowed(state, "decision"):
            return {}
        try:
            decision = self.decide(request, state, state.retries > 0)
        except (OSError, ValueError, RuntimeError) as exc:
            LOG.warning("Advisory failed in %s (%s)", state.run_id, type(exc).__name__)
            return {
                **_failure(
                    state,
                    "decision",
                    "advisory_unavailable",
                    "The guidance tools did not produce a usable advisory.",
                ),
                "decision": None,
            }
        return _patch(
            state,
            "decision",
            {
                "tool_result": decision.model_dump(mode="json"),
                "retrieved_chunk_ids": [item.chunk_id for item in decision.retrieved],
                "retrieval_scores": {
                    item.chunk.citation.chunk_id: item.similarity
                    for item in decision.retrieved_chunks
                },
            },
            decision=decision,
            failure=None,
        )

    def verify(self, state: AgentState) -> dict[str, Any]:
        reference = state.created_at
        if (
            state.plan
            and state.plan.explicit_date
            and state.snapshot
            and state.snapshot.historical
            and state.snapshot.freshness != "stale"
        ):
            reference = state.snapshot.observed_at
        assessment = assess(
            state.evidence,
            _advisory_request(state),
            state.decision,
            state.quality,
            reference,
            self.settings,
            state.failure,
        )
        if state.plan and state.snapshot:
            if state.evidence.phase is None and state.failure is None:
                assessment.checks.append(
                    Check(
                        name="phase_coverage",
                        passed=False,
                        severity="warning",
                        reason="IMD gridded rainfall is unavailable for this issue date.",
                    )
                )
        if state.evidence.forecast is not None:
            validation_keys = {(item.region, item.lead, item.model) for item in state.quality}
            forecasts = state.evidence.forecast.values
            if any(
                (item.district_id.split("/")[0], item.lead, item.model) not in validation_keys
                for item in forecasts
            ):
                assessment.checks.append(
                    Check(
                        name="validation_coverage",
                        passed=False,
                        severity="warning",
                        reason="Validation metrics do not cover every forecast date and model.",
                    )
                )
        retry = None
        errors = [check for check in assessment.checks if check.severity == "error"]
        if errors and state.retries == 0:
            retry = errors[0].retry_agent
        return _patch(
            state,
            "verifier",
            {**assessment.model_dump(mode="json"), "retry_agent": retry},
            assessment=assessment,
            retry_agent=retry,
            retries=state.retries + int(retry is not None),
        )

    @staticmethod
    def route_verification(state: AgentState) -> Route:
        if state.retry_agent is not None and state.retry_agent != "orchestrator":
            return state.retry_agent
        if state.assessment and any(check.severity == "error" for check in state.assessment.checks):
            return "fallback"
        return "audit"

    def fallback(self, state: AgentState) -> dict[str, Any]:
        return _patch(
            state,
            "fallback",
            {"reason": "Verification did not clear the run."},
            result=self._result(state, Outcome.FALLBACK),
        )

    @staticmethod
    def _result(state: AgentState, outcome: Outcome) -> RunResult:
        if state.assessment is None:
            raise RuntimeError("The Verifier must assess each run")
        plan, snapshot = state.plan, state.snapshot
        candidate = state.decision.advisory if state.decision else None
        fallback = outcome == Outcome.FALLBACK
        notes = list(snapshot.notes if snapshot else [])
        notes.extend(check.reason for check in state.assessment.checks if not check.passed)
        if fallback:
            notes.append("Forecast confidence is low. Check the latest official IMD bulletin.")
        if candidate is not None and not fallback:
            candidate = candidate.model_copy(
                update={
                    "confidence": state.assessment.confidence,
                    "caveats": list(dict.fromkeys([*candidate.caveats, *notes])),
                }
            )
        return RunResult(
            run_id=state.run_id,
            created_at=state.created_at,
            outcome=outcome,
            region=plan.region if plan else None,
            requested_issue_date=plan.issue_date if plan else None,
            source_issue_date=snapshot.issue_date if snapshot else None,
            source=snapshot.source if snapshot else None,
            historical=bool(snapshot and snapshot.historical),
            data_freshness=state.evidence.data_freshness,
            notices=list(dict.fromkeys(notes)),
            advisory=None if fallback else candidate,
            forecasts=(
                state.evidence.forecast.values if state.evidence.forecast and not fallback else []
            ),
            phase=state.evidence.phase.value if state.evidence.phase and not fallback else None,
            observations=(
                [
                    DailyObservation(
                        district_id=row.district_id,
                        date=row.date,
                        rainfall_mm=rain,
                        high_c=row.features.get("tmax_c"),
                        low_c=row.features.get("tmin_c"),
                    )
                    for row in snapshot.rows
                    if row.date == snapshot.issue_date
                    and (rain := row.features.get("rain_observed_mm")) is not None
                ]
                if snapshot and snapshot.source == "OPEN_METEO_PROVISIONAL" and not fallback
                else []
            ),
            assessment=state.assessment,
        )

    def audit(self, state: AgentState) -> dict[str, Any]:
        result = state.result
        if result is None:
            if state.assessment is None:
                raise RuntimeError("Missing verification")
            warning = any(not check.passed for check in state.assessment.checks)
            warning |= bool(state.decision and state.decision.advisory.caveats)
            warning |= bool(state.snapshot and state.snapshot.notes)
            result = self._result(state, Outcome.CAVEATS if warning else Outcome.APPROVED)
        self.audit_store.save(
            AuditRecord(request=state.request, plan=state.plan, events=state.events, result=result)
        )
        return {"result": result}
