"""Fixed forecast horizons, IMD thresholds, and model search settings."""

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import yaml
from pydantic import Field, model_validator

from monsoon.config import ConfigModel

LEADS = tuple(range(1, 8))
QUANTILES = np.array([0.1, 0.5, 0.9])
HEAVY_MM = 64.5
IMD_THRESHOLDS_SOURCE = (
    "https://mausam.imd.gov.in/imd_latest/contents/pdf/forecasting_sop.pdf#page=25"
)
CANDIDATES = ("climatology", "persistence", "rf", "xgb", "lstm")


def rain_category(mm: float) -> str:
    amount = Decimal(str(mm))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Rainfall must be nonnegative and finite")
    amount = amount.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    for threshold, name in (
        ("204.5", "extremely_heavy"),
        ("115.6", "very_heavy"),
        ("64.5", "heavy"),
    ):
        if amount >= Decimal(threshold):
            return name
    return "below_heavy"


class RFSettings(ConfigModel):
    trees: int = Field(ge=1)
    max_depth: int = Field(ge=1)
    min_leaf: int = Field(ge=1)


class XGBSettings(ConfigModel):
    trees: int = Field(ge=1)
    max_depth: int = Field(ge=1)
    learning_rate: float = Field(gt=0, le=1)


class LSTMSettings(ConfigModel):
    hidden: int = Field(ge=1)
    epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0, le=1)


class ForecastSettings(ConfigModel):
    seed: int = Field(ge=0)
    threads: int = Field(ge=1)
    sequence_days: int = Field(ge=2, le=60)
    cv_years: list[int] = Field(min_length=2)
    issue_months: list[int] = Field(min_length=1)
    score_months: list[int] = Field(min_length=1)
    alert_probability: float = Field(gt=0, lt=1)
    rf: list[RFSettings] = Field(min_length=1)
    xgb: list[XGBSettings] = Field(min_length=1)
    lstm: list[LSTMSettings] = Field(min_length=1)

    @model_validator(mode="after")
    def ordered(self) -> "ForecastSettings":
        if self.cv_years != sorted(set(self.cv_years)):
            raise ValueError("cv_years must be unique and in chronological order")
        if any(not 1 <= month <= 12 for month in self.issue_months + self.score_months):
            raise ValueError("Month numbers must be in 1–12")
        return self


def load_settings(path: Path) -> ForecastSettings:
    return ForecastSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
