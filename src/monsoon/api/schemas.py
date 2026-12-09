"""Requests, responses and error schemas for API version one."""

from datetime import date
from typing import Any, Literal

from pydantic import Field

from monsoon.agents.state import DistrictInfo, Outcome
from monsoon.config import ConfigModel
from monsoon.evaluation.ablation import Comparison
from monsoon.rag.contracts import Freshness, Persona


class Health(ConfigModel):
    status: Literal["ok"] = "ok"
    api_version: str = "v1"
    model_registry_id: str


class RegionGroup(ConfigModel):
    id: str
    name: str
    districts: list[DistrictInfo]


class Regions(ConfigModel):
    states: list[RegionGroup]


class AdvisoryInput(ConfigModel):
    region: str = Field(min_length=1, max_length=120)
    issue_date: date | None = None
    persona: Persona = Persona.FARMER
    query: str = Field(default="", max_length=1000)


class ChatInput(ConfigModel):
    message: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    region: str | None = Field(default=None, max_length=120)
    context_region: str | None = Field(default=None, max_length=120)
    issue_date: date | None = None
    persona: Persona = Persona.FARMER


class AlertRow(ConfigModel):
    district_id: str
    valid_date: date
    lead: int
    heavy_probability: float
    median_mm: float
    median_category: str
    meets_alert_threshold: bool
    run_id: str


class AlertScope(ConfigModel):
    region: str
    source_issue_date: date | None
    data_freshness: Freshness
    outcome: Outcome
    run_id: str
    eligible: bool


class Alerts(ConfigModel):
    requested_issue_date: date
    historical: bool
    alert_threshold: float
    districts: list[AlertRow]
    scopes: list[AlertScope]
    notices: list[str]


class Choice(ConfigModel):
    model: str
    validation_mae: float
    validation_coverage_80: float


class ForecastMetric(ConfigModel):
    region: str
    lead: int
    model: str
    n: int
    mae: float
    rmse: float
    r2: float | None
    coverage_80: float
    width_mm: float
    heavy_events: int
    heavy_hits: int
    heavy_misses: int
    heavy_false_alarms: int
    heavy_pod: float | None
    heavy_far: float | None
    heavy_csi: float | None
    heavy_brier: float
    heavy_mae: float | None
    mae_by_year: dict[str, float]
    skill_vs_climatology: float | None
    skill_vs_persistence: float | None


class RegistryView(ConfigModel):
    run_id: str
    training: tuple[int, int]
    validation: tuple[int, int]
    states: list[str]
    input_hashes: dict[str, str]
    seed: int
    settings: dict[str, Any]
    hyperparameters: dict[str, Any]
    training_cv: dict[str, Any]
    selected_by_region_and_lead: dict[str, dict[str, Choice]]
    validation_metrics: list[ForecastMetric]
    heavy_threshold_mm: float
    imd_threshold_source: str


class ForecastEvaluation(ConfigModel):
    run_id: str
    test_years: tuple[int, int]
    score_months: list[int]
    alert_probability: float
    candidates: list[str]
    test_metrics: list[ForecastMetric]
    selected_test_metrics: list[ForecastMetric]


class Evaluation(ConfigModel):
    prediction: ForecastEvaluation | None
    detection: dict[str, Any] | None
    latency: dict[str, Any] | None
    ablation: Comparison | None = None


class ErrorDetail(ConfigModel):
    field: str
    reason: str


class ErrorInfo(ConfigModel):
    code: str
    message: str
    request_id: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(ConfigModel):
    error: ErrorInfo
