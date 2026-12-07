"""Shared contracts for approved sources and weather advisory inputs and outputs."""

from datetime import date as Date
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, HttpUrl, model_validator

from monsoon.config import ConfigModel
from monsoon.detection.rules import Mode, PhaseResult
from monsoon.prediction.runtime import ForecastDay


class Persona(StrEnum):
    FARMER = "farmer"
    MUNICIPAL_OFFICER = "municipal_officer"
    RESERVOIR_OPERATOR = "reservoir_operator"
    STUDENT_RESEARCHER = "student_researcher"


class Source(ConfigModel):
    doc_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    title: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    url: HttpUrl | None = None
    accessed_on: Date | None = None
    licence_note: str = Field(min_length=1)
    file: str
    status: Literal["template", "verified"]
    personas: list[Persona] = Field(min_length=1)
    regions: list[str] = Field(min_length=1)
    topics: list[str] = Field(default_factory=list)
    guidance_sections: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def review_required(self) -> "Source":
        if self.status == "verified" and (self.url is None or self.accessed_on is None):
            raise ValueError("Verified sources require a URL and access date")
        return self


class SourceList(ConfigModel):
    sources: list[Source]


class Citation(ConfigModel):
    chunk_id: str
    doc_id: str
    title: str
    publisher: str
    url: HttpUrl
    section: str
    page: int | None = None


class Chunk(ConfigModel):
    citation: Citation
    text: str
    personas: list[Persona]
    regions: list[str]
    topics: list[str]
    guidance: bool


class RetrievedChunk(ConfigModel):
    chunk: Chunk
    similarity: float


class ForecastEvidence(ConfigModel):
    tool_call_id: str = Field(min_length=1)
    values: list[ForecastDay]

    @model_validator(mode="after")
    def one_issue(self) -> "ForecastEvidence":
        keys = {(value.district_id, value.lead) for value in self.values}
        issues = {value.issue_date for value in self.values}
        if len(keys) != len(self.values) or len(issues) > 1:
            raise ValueError("Forecast evidence must have a single issue date and unique leads")
        return self


class PhaseEvidence(ConfigModel):
    tool_call_id: str = Field(min_length=1)
    value: PhaseResult


class Freshness(ConfigModel):
    status: Literal["current", "provisional", "stale", "unavailable"] = "unavailable"
    observed_at: datetime | None = None


class ToolEvidence(ConfigModel):
    forecast: ForecastEvidence | None = None
    phase: PhaseEvidence | None = None
    data_freshness: Freshness = Field(default_factory=Freshness)


class AdvisoryRequest(ConfigModel):
    persona: Persona
    region: str = Field(min_length=1, max_length=120)
    query: str = Field(default="", max_length=1000)


class Fact(ConfigModel):
    name: str
    value: int | float | str
    unit: Literal["mm", "probability", "date", "phase", "days", "hours"]
    source_tool: Literal["rainfall_forecast", "monsoon_detection"]
    tool_call_id: str
    district_id: str | None = None
    valid_date: Date | None = None


class Recommendation(ConfigModel):
    text: str = Field(min_length=1, max_length=1600)
    citations: list[str] = Field(min_length=1, max_length=6)
    rationale: str = Field(min_length=1, max_length=500)


class Draft(ConfigModel):
    headline: str = Field(min_length=1, max_length=240)
    recommendations: list[Recommendation] = Field(max_length=10)


class DistrictRisk(ConfigModel):
    district_id: str
    valid_date: Date
    lead: int = Field(ge=1, le=3)
    heavy_probability: float = Field(ge=0, le=1)
    source_tool: Literal["rainfall_forecast"] = "rainfall_forecast"
    tool_call_id: str


class Advisory(ConfigModel):
    persona: Persona
    region: str
    valid_dates: list[Date]
    headline: str
    facts: list[Fact]
    recommendations: list[Recommendation]
    citations: list[Citation]
    confidence: float | None = Field(default=None, ge=0, le=1)
    caveats: list[str]
    mode: Mode | None
    data_freshness: Freshness
    guidance_status: Literal["grounded", "no_verified_guidance", "insufficient_guidance"]
    ranked_districts: list[DistrictRisk] = Field(default_factory=list)
    evidence: ToolEvidence | None = None


class AdvisoryResult(ConfigModel):
    advisory: Advisory
    retrieved: list[Citation]
    retrieved_chunks: list[RetrievedChunk] = Field(default_factory=list, exclude=True)
    provider_attempts: list[str]
    used_template: bool
