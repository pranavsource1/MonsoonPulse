"""Configuration for rule thresholds and classifier reproducibility."""

from datetime import date
from pathlib import Path

import yaml
from pydantic import Field, model_validator

from monsoon.config import ConfigModel


class AtmosphericSettings(ConfigModel):
    enabled: bool = False
    wind_top_hpa_max: float = Field(gt=0, le=1000)
    u850_knots_min: float = Field(gt=0)
    olr_w_m2_max: float = Field(gt=0)


class ForestSettings(ConfigModel):
    seed: int = Field(ge=0)
    trees: int = Field(ge=1)
    max_depth: int = Field(ge=1)
    min_leaf: int = Field(ge=1)
    min_prior_years: int = Field(ge=1)
    watch_probability: float = Field(gt=0.5, le=1)
    disagreement_probability: float = Field(gt=0.5, le=1)


class DetectionSettings(ConfigModel):
    onset_first: str
    onset_last: str
    wet_mm: float = Field(gt=0)
    wet_fraction: float = Field(gt=0, le=1)
    min_grid_coverage: float = Field(gt=0, le=1)
    activity_first: str
    activity_last: str
    active_z: float = Field(gt=0)
    break_z: float = Field(lt=0)
    spell_days: int = Field(ge=2)
    withdrawal_first: str
    withdrawal_overrides: dict[str, str] = Field(default_factory=dict)
    withdrawal_mm: float = Field(gt=0)
    withdrawal_days: int = Field(ge=1)
    climatology_radius_days: int = Field(ge=0, le=30)
    core_box: tuple[float, float, float, float]
    full_criteria: AtmosphericSettings
    classifier: ForestSettings

    @model_validator(mode="after")
    def validate_windows(self) -> "DetectionSettings":
        for value in (
            self.onset_first,
            self.onset_last,
            self.activity_first,
            self.activity_last,
            self.withdrawal_first,
            *self.withdrawal_overrides.values(),
        ):
            if date.fromisoformat(f"2001-{value}").strftime("%m-%d") != value:
                raise ValueError(f"Expected MM-DD, found {value}")
        if self.onset_first > self.onset_last or self.activity_first > self.activity_last:
            raise ValueError("Date windows must be chronological within one calendar year")
        west, south, east, north = self.core_box
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("Expected a WGS84 core box as west, south, east, north")
        return self

    def withdrawal_gate(self, region: str) -> str:
        state = region.partition("/")[0]
        return self.withdrawal_overrides.get(
            region, self.withdrawal_overrides.get(state, self.withdrawal_first)
        )


def load_detection_settings(path: Path) -> DetectionSettings:
    return DetectionSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
