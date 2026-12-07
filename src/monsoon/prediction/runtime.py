"""Read the validation registry and issue a seven-day district forecast."""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from monsoon.prediction.baselines import Prediction
from monsoon.prediction.config import LEADS, rain_category
from monsoon.prediction.data import Samples
from monsoon.prediction.pipeline import ModelRegistry


class ForecastDay(BaseModel):
    district_id: str
    issue_date: date
    valid_date: date
    lead: int = Field(ge=1, le=7)
    model: str
    point_mm: float = Field(ge=0, allow_inf_nan=False)
    low_mm: float = Field(ge=0, allow_inf_nan=False)
    median_mm: float = Field(ge=0, allow_inf_nan=False)
    high_mm: float = Field(ge=0, allow_inf_nan=False)
    heavy_probability: float = Field(ge=0, le=1)
    median_category: str

    @model_validator(mode="after")
    def chronological(self) -> "ForecastDay":
        if not self.low_mm <= self.median_mm <= self.high_mm:
            raise ValueError("Forecast interval quantiles must be ordered")
        if (self.valid_date - self.issue_date).days != self.lead:
            raise ValueError("Forecast date and lead do not agree")
        return self


class PredictionEngine:
    def __init__(self, registry: Path) -> None:
        self.registry = ModelRegistry(registry)

    def forecast(self, history: pd.DataFrame) -> list[ForecastDay]:
        required = {"district_id", "region", "date", "phase", "rain_observed_mm"}
        if missing := required - set(history.columns):
            raise ValueError(f"Forecast history is missing fields: {sorted(missing)}")
        length = self.registry.settings.sequence_days
        if (
            len(history) < length
            or history["district_id"].nunique() != 1
            or history["region"].nunique() != 1
        ):
            raise ValueError(f"Provide at least {length} days for exactly one district and region")
        table = history.sort_values("date").reset_index(drop=True)
        latest = table.tail(length).reset_index(drop=True)
        dates = latest["date"].to_numpy(dtype="datetime64[D]")
        if not np.all(np.diff(dates) == np.timedelta64(1, "D")):
            raise ValueError("Forecast history needs consecutive daily rows")
        district = str(latest["district_id"].iloc[-1])
        region = str(latest["region"].iloc[-1])
        choices = self.registry.meta["selected_by_region_and_lead"].get(region)
        if (
            choices is None
            or district not in self.registry.pre.climate.table.index.get_level_values("district_id")
        ):
            raise ValueError(f"District is outside registered training coverage: {district}")
        observed = table["rain_observed_mm"].dropna()
        if observed.empty:
            raise ValueError("Forecast history contains no observed rainfall")
        issue = dates[-1:]
        valid = issue[:, None] + np.array(LEADS, dtype="timedelta64[D]")
        inputs = Samples(
            self.registry.pre.transform(latest),
            np.array([length - 1]),
            np.array([district]),
            np.array([region]),
            issue,
            valid,
            np.full((1, len(LEADS)), np.nan),
            np.array([observed.iloc[-1]], dtype=float),
            length,
        )
        required_models = {choice["model"] for choice in choices.values()}
        output: dict[str, Prediction] = {}
        for name in required_models:
            if name == "climatology":
                output[name] = self.registry.pre.climate.predict(inputs)
            elif name == "persistence":
                output[name] = self.registry.persistence.predict(inputs)
            else:
                output[name] = self.registry.models[name].predict(inputs)
        forecasts = []
        for day, lead in enumerate(LEADS):
            model = choices[str(lead)]["model"]
            prediction = output[model]
            low, median, high = prediction.quantiles[0, day]
            forecasts.append(
                ForecastDay(
                    district_id=district,
                    issue_date=pd.Timestamp(issue[0]).date(),
                    valid_date=pd.Timestamp(valid[0, day]).date(),
                    lead=lead,
                    model=model,
                    point_mm=float(prediction.point[0, day]),
                    low_mm=float(low),
                    median_mm=float(median),
                    high_mm=float(high),
                    heavy_probability=float(prediction.heavy_probability[0, day]),
                    median_category=rain_category(float(median)),
                )
            )
        return forecasts
