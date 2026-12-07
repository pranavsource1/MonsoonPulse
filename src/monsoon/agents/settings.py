"""Configuration shared by the graph, cache and scheduler."""

from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import Field, HttpUrl, model_validator

from monsoon.config import ConfigModel


class FeedSettings(ConfigModel):
    enabled: bool
    url: HttpUrl
    timeout_seconds: float = Field(gt=0, le=30)
    past_days: int = Field(ge=16, le=92)


class AgentSettings(ConfigModel):
    data_config: Path
    rag_config: Path
    verifier_config: Path
    data_artifacts: Path
    phase_artifacts: Path
    model_registry: Path
    database: Path
    audit_jsonl: Path
    timezone: str
    schedule_hour: int = Field(ge=0, le=23)
    schedule_minute: int = Field(ge=0, le=59)
    history_days: int = Field(ge=16, le=92)
    open_meteo: FeedSettings

    @model_validator(mode="after")
    def validate_timezone(self) -> "AgentSettings":
        ZoneInfo(self.timezone)
        return self


class Weights(ConfigModel):
    freshness: float = Field(gt=0)
    skill: float = Field(gt=0)
    interval_calibration: float = Field(gt=0)
    phase_agreement: float = Field(gt=0)
    retrieval: float = Field(gt=0)


class VerifierSettings(ConfigModel):
    heavy_probability: float = Field(gt=0, lt=1)
    alert_leads: int = Field(ge=1, le=7)
    dry_high_mm: float = Field(ge=0)
    strong_disagreement: float = Field(gt=0, le=1)
    stale_after_hours: float = Field(gt=0)
    provisional_after_hours: float = Field(gt=0)
    max_interval_ratio: float = Field(gt=0)
    interval_floor_mm: float = Field(gt=0)
    nominal_coverage: float = Field(gt=0, lt=1)
    weights: Weights


def load_agent_settings(path: Path) -> AgentSettings:
    return AgentSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_verifier_settings(path: Path) -> VerifierSettings:
    return VerifierSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
