"""Validation and resolution of the Phase 1 configuration."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Paths(ConfigModel):
    raw: Path
    processed: Path
    reports: Path
    boundaries: Path
    district_names: Path


class Study(ConfigModel):
    start_year: int = Field(ge=1901, le=2200)
    end_year: int = Field(ge=1901, le=2200)
    train_end_year: int = Field(ge=1901, le=2200)
    validation_end_year: int = Field(ge=1901, le=2200)
    pilot_states: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def chronological(self) -> "Study":
        if self.start_year > self.end_year:
            raise ValueError("start_year must be no later than end_year")
        if self.train_end_year >= self.validation_end_year:
            raise ValueError("train_end_year must precede validation_end_year")
        return self


class Boundaries(ConfigModel):
    state_property: str
    district_property: str


class Quality(ConfigModel):
    min_grid_fraction: float = Field(gt=0, le=1)
    max_short_gap_days: int = Field(ge=0)
    suspect_rain_mm: float = Field(gt=0)
    dry_day_mm: float = Field(ge=0)


class Imd(ConfigModel):
    include_temperature: bool
    download_timeout_seconds: int = Field(gt=0)
    coordinate_aliases: dict[str, list[str]]
    variable_aliases: dict[str, list[str]]
    fill_values: dict[str, list[float]]


class DataConfig(ConfigModel):
    paths: Paths
    study: Study
    boundaries: Boundaries
    quality: Quality
    imd: Imd


def load_config(path: Path, root: Path) -> DataConfig:
    config = DataConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    for field in Paths.model_fields:
        setattr(config.paths, field, (root / getattr(config.paths, field)).resolve())
    return config
