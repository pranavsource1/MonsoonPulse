"""Typed graph inputs, tool results, verification decisions and public outputs."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from monsoon.config import ConfigModel
from monsoon.detection.rules import PhaseResult
from monsoon.prediction.runtime import ForecastDay
from monsoon.rag.contracts import Advisory, AdvisoryResult, Freshness, Persona, ToolEvidence

AgentName = Literal["orchestrator", "data", "detection", "prediction", "decision"]


class Intent(StrEnum):
    STATUS = "status"
    FORECAST = "forecast"
    ADVISORY = "advisory"


class Outcome(StrEnum):
    APPROVED = "APPROVED"
    CAVEATS = "APPROVED_WITH_CAVEATS"
    FALLBACK = "FALLBACK"


class WeatherRequest(ConfigModel):
    region: str | None = Field(default=None, max_length=120)
    context_region: str | None = Field(default=None, max_length=120)
    issue_date: date | None = None
    intent: Intent | None = None
    query: str = Field(default="", max_length=1000)
    persona: Persona = Persona.FARMER


class DistrictInfo(ConfigModel):
    id: str
    name: str
    state: str


class Plan(ConfigModel):
    region: str
    districts: list[str]
    issue_date: date
    explicit_date: bool
    intent: Intent


class FeatureRow(ConfigModel):
    district_id: str
    region: str
    date: date
    phase: str
    features: dict[str, float | None]

    def as_mapping(self) -> dict[str, Any]:
        return {
            **self.features,
            "district_id": self.district_id,
            "region": self.region,
            "date": self.date,
            "phase": self.phase,
        }


class Snapshot(ConfigModel):
    region: str
    issue_date: date
    observed_at: datetime
    loaded_at: datetime
    source: str
    freshness: Literal["current", "provisional", "stale"]
    historical: bool
    hashes: dict[str, str]
    rows: list[FeatureRow]
    phase: PhaseResult | None = None
    notes: list[str] = Field(default_factory=list)


class ModelQuality(ConfigModel):
    region: str
    lead: int
    model: str
    skill: float | None
    coverage: float | None


class Failure(ConfigModel):
    agent: AgentName
    code: str
    reason: str
    retryable: bool = True


class Check(ConfigModel):
    name: str
    passed: bool
    severity: Literal["info", "warning", "error"]
    reason: str
    retry_agent: AgentName | None = None


class Assessment(ConfigModel):
    checks: list[Check]
    confidence: float | None
    components: dict[str, float | None]


class TraceEvent(ConfigModel):
    agent: str
    attempt: int
    details: dict[str, Any]


class DailyObservation(ConfigModel):
    district_id: str
    date: date
    rainfall_mm: float = Field(ge=0, allow_inf_nan=False)
    high_c: float | None = None
    low_c: float | None = None


class RunResult(ConfigModel):
    run_id: str
    created_at: datetime
    outcome: Outcome
    region: str | None
    requested_issue_date: date | None
    source_issue_date: date | None
    source: str | None
    historical: bool
    data_freshness: Freshness
    notices: list[str]
    advisory: Advisory | None
    forecasts: list[ForecastDay]
    phase: PhaseResult | None
    observations: list[DailyObservation] = Field(default_factory=list)
    assessment: Assessment


class AuditRecord(ConfigModel):
    request: WeatherRequest
    plan: Plan | None
    events: list[TraceEvent]
    result: RunResult


class AgentState(ConfigModel):
    request: WeatherRequest
    run_id: str
    created_at: datetime
    plan: Plan | None = None
    snapshot: Snapshot | None = None
    evidence: ToolEvidence = Field(default_factory=ToolEvidence)
    quality: list[ModelQuality] = Field(default_factory=list)
    decision: AdvisoryResult | None = None
    failure: Failure | None = None
    assessment: Assessment | None = None
    retries: int = 0
    retry_agent: AgentName | None = None
    events: list[TraceEvent] = Field(default_factory=list)
    result: RunResult | None = None
