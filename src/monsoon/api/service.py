"""Use verified graph results and cached artifacts to serve the API."""

from collections import OrderedDict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any

from monsoon.agents.graph import WeatherGraph
from monsoon.agents.routing import RouteError, parse_query
from monsoon.agents.runtime import RegisteredPredictor, build_runtime
from monsoon.agents.settings import AgentSettings, load_agent_settings
from monsoon.agents.state import Check, Intent, Outcome, Plan, RunResult, WeatherRequest
from monsoon.agents.weather import latest_artifact
from monsoon.api.errors import APIProblem
from monsoon.api.schemas import (
    AlertRow,
    Alerts,
    AlertScope,
    Evaluation,
    ForecastEvaluation,
    RegionGroup,
    Regions,
    RegistryView,
)
from monsoon.api.settings import APISettings
from monsoon.config import load_config
from monsoon.evaluation.ablation import Comparison
from monsoon.prediction.data import read_manifest, region_key

CacheKey = tuple[str, date, Intent, bool]


class ResultCache:
    """Keep recently verified dashboard responses in memory for a short time."""

    def __init__(self, seconds: int, capacity: int = 512) -> None:
        self.seconds = seconds
        self.capacity = capacity
        self._entries: OrderedDict[CacheKey, tuple[float, RunResult]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: CacheKey) -> RunResult | None:
        with self._lock:
            value = self._entries.get(key)
            if value is None:
                return None
            expires, result = value
            if expires <= monotonic():
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return result

    def put(self, key: CacheKey, result: RunResult) -> None:
        with self._lock:
            self._entries[key] = (monotonic() + self.seconds, result)
            self._entries.move_to_end(key)
            if len(self._entries) > self.capacity:
                self._entries.popitem(last=False)


class WeatherService:
    def __init__(
        self,
        runtime: WeatherGraph,
        registry: RegistryView,
        settings: APISettings,
        agent_settings: AgentSettings,
        states: list[str],
        prediction: ForecastEvaluation | None = None,
        detection: dict[str, Any] | None = None,
    ) -> None:
        self.runtime = runtime
        self.registry = registry
        self.settings = settings
        self.agent_settings = agent_settings
        self.pilot_states = states
        self.prediction = prediction
        self.detection = detection
        self.cache = ResultCache(settings.cache_seconds)
        groups: dict[str, RegionGroup] = {}
        for district in runtime.districts:
            key = region_key(district.state)
            groups.setdefault(key, RegionGroup(id=key, name=district.state, districts=[]))
            groups[key].districts.append(district)
        self.regions = Regions(states=[groups[key] for key in sorted(groups)])

    def _plan(self, request: WeatherRequest, now: datetime) -> Plan:
        try:
            return parse_query(
                request, self.runtime.districts, self.runtime.aliases, now, self.runtime.zone
            )
        except RouteError as exc:
            if "supported state or district" in str(exc) or "no prepared" in str(exc):
                raise APIProblem(404, "region_not_found", str(exc)) from exc
            raise APIProblem(422, "invalid_issue_date", str(exc)) from exc

    def _registered(self, result: RunResult) -> bool:
        trace = self.runtime.audit_store.get(result.run_id)
        return bool(
            trace
            and any(
                event.details.get("model_registry_id") == self.registry.run_id
                for event in trace.events
                if event.agent == "prediction"
            )
        )

    def _persisted(self, plan: Plan, now: datetime) -> RunResult | None:
        candidates = []
        for key in dict.fromkeys([plan.region, plan.region.split("/")[0]]):
            record = self.runtime.audit_store.forecast(key, plan.issue_date)
            if record is None or record.source_issue_date is None:
                continue
            if not plan.explicit_date and record.historical:
                continue
            exact = record.source_issue_date == plan.issue_date
            if not exact and (plan.explicit_date or self.agent_settings.open_meteo.enabled):
                continue
            if plan.intent == Intent.STATUS and record.phase is None and not record.observations:
                continue
            if not self._registered(record):
                continue
            districts = set(plan.districts)
            values = [item for item in record.forecasts if item.district_id in districts]
            if {(item.district_id, item.lead) for item in values} != {
                (district, lead) for district in districts for lead in range(1, 8)
            }:
                continue
            candidates.append((record.source_issue_date, record, values))
        if not candidates:
            return None
        _, result, values = max(candidates, key=lambda item: item[0])
        selected = result.model_copy(
            update={
                "region": plan.region,
                "requested_issue_date": plan.issue_date,
                "advisory": None,
                "observations": [r for r in result.observations if r.district_id in plan.districts],
                "forecasts": [] if plan.intent == Intent.STATUS else values,
            }
        )
        observation = result.data_freshness.observed_at
        expired = (
            observation is not None
            and observation.utcoffset() is not None
            and (now - observation).total_seconds() > 3600 * self.runtime.settings.stale_after_hours
        )
        if plan.explicit_date and result.historical:
            return selected
        if result.source_issue_date != plan.issue_date or expired:
            message = "This is the last verified forecast snapshot. Check its issue date."
            checks = [item for item in selected.assessment.checks if item.name != "data_freshness"]
            checks.append(
                Check(name="data_freshness", passed=False, severity="warning", reason=message)
            )
            assessment = selected.assessment.model_copy(
                update={
                    "checks": checks,
                    "confidence": None,
                    "components": {**selected.assessment.components, "freshness": 0.25},
                }
            )
            return selected.model_copy(
                update={
                    "outcome": Outcome.CAVEATS,
                    "assessment": assessment,
                    "data_freshness": selected.data_freshness.model_copy(
                        update={"status": "stale"}
                    ),
                    "notices": list(dict.fromkeys([*selected.notices, message])),
                }
            )
        return selected

    def weather(self, region: str, issue: date | None, intent: Intent) -> RunResult:
        now = self.runtime.clock()
        request = WeatherRequest(region=region, issue_date=issue, intent=intent)
        plan = self._plan(request, now)
        key = (plan.region, plan.issue_date, intent, plan.explicit_date)
        if cached := self.cache.get(key):
            return cached
        result = self._persisted(plan, now) or self.runtime.run(request)
        if result.outcome != Outcome.FALLBACK:
            self.cache.put(key, result)
        return result

    def advisory(self, request: WeatherRequest) -> RunResult:
        self._plan(request, self.runtime.clock())
        return self.runtime.run(request)

    def chat(self, request: WeatherRequest) -> RunResult:
        # An unresolved free-text request still receives the graph's audited fallback.
        return self.runtime.run(request)

    def alerts(self, state: str | None, issue: date | None) -> Alerts:
        if state is not None:
            plan = self._plan(
                WeatherRequest(region=state, issue_date=issue, intent=Intent.FORECAST),
                self.runtime.clock(),
            )
            if "/" in plan.region:
                raise APIProblem(422, "invalid_state", "Filter alerts by a state.")
            states = [plan.region]
        else:
            states = [group.id for group in self.regions.states]
        local_today = self.runtime.clock().astimezone(self.runtime.zone).date()
        target = issue or (local_today - timedelta(days=1))
        threshold = self.runtime.settings.heavy_probability
        scopes: list[AlertScope] = []
        rows: list[AlertRow] = []
        for region in states:
            result = self.weather(region, issue, Intent.FORECAST)
            enabled = bool(
                result.outcome != Outcome.FALLBACK
                and result.source_issue_date == target
                and result.forecasts
                and (issue is not None or result.data_freshness.status != "stale")
            )
            scopes.append(
                AlertScope(
                    region=region,
                    source_issue_date=result.source_issue_date,
                    data_freshness=result.data_freshness,
                    outcome=result.outcome,
                    run_id=result.run_id,
                    eligible=enabled,
                )
            )
            if not enabled:
                continue
            peaks: dict[str, AlertRow] = {}
            for item in result.forecasts:
                if item.lead > 3:
                    continue
                candidate = AlertRow(
                    district_id=item.district_id,
                    valid_date=item.valid_date,
                    lead=item.lead,
                    heavy_probability=item.heavy_probability,
                    median_mm=item.median_mm,
                    median_category=item.median_category,
                    meets_alert_threshold=item.heavy_probability >= threshold,
                    run_id=result.run_id,
                )
                prior = peaks.get(item.district_id)
                if prior is None or (candidate.heavy_probability, -candidate.lead) > (
                    prior.heavy_probability,
                    -prior.lead,
                ):
                    peaks[item.district_id] = candidate
            rows.extend(peaks.values())
        rows.sort(key=lambda item: (-item.heavy_probability, item.district_id))
        notices = []
        if not rows:
            notices.append("No verified rankings are available for the requested issue date.")
        elif any(not item.eligible for item in scopes):
            notices.append("The ranking covers only the states with a verified issue-day forecast.")
        return Alerts(
            requested_issue_date=target,
            historical=issue is not None,
            alert_threshold=threshold,
            districts=rows,
            scopes=scopes,
            notices=notices,
        )

    def evaluation(self) -> Evaluation:
        latency = _read_optional(self.settings.benchmark_report)
        ablation = _read_optional(self.settings.ablation_report)
        return Evaluation(
            prediction=self.prediction,
            detection=self.detection,
            latency=latency,
            ablation=(
                Comparison.model_validate(ablation)
                if ablation and ablation.get("registry_id") == self.registry.run_id
                else None
            ),
        )


def _read_optional(path: Path) -> dict[str, Any] | None:
    return read_manifest(path.parent, path.name) if path.is_file() else None


def build_service(settings: APISettings) -> WeatherService:
    agent_settings = load_agent_settings(settings.agents_config)
    predictor = RegisteredPredictor(agent_settings)
    info = predictor.engine.registry.meta
    registry = RegistryView.model_validate({name: info[name] for name in RegistryView.model_fields})
    runtime = build_runtime(agent_settings, predictor=predictor, warm_guidance=True)
    states = load_config(agent_settings.data_config, Path.cwd()).study.pilot_states
    phase_path = latest_artifact(agent_settings.phase_artifacts, "metrics.json")
    prediction = _read_optional(settings.prediction_reports / registry.run_id / "metrics.json")
    return WeatherService(
        runtime,
        registry,
        settings,
        agent_settings,
        states,
        ForecastEvaluation.model_validate(prediction) if prediction else None,
        _read_optional(phase_path / "metrics.json"),
    )


ServiceFactory = Callable[[APISettings], WeatherService]
