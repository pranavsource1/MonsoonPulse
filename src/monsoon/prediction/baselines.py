"""Training-only climatology, persistence and input scaling."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from monsoon.prediction.config import HEAVY_MM, LEADS, QUANTILES
from monsoon.prediction.data import BASE_VARIABLES, NUMERIC, PHASE_NAMES, Samples, calendar_slots


@dataclass(frozen=True)
class Prediction:
    point: np.ndarray
    quantiles: np.ndarray
    heavy_probability: np.ndarray

    @classmethod
    def from_quantiles(cls, quantiles: np.ndarray, probability: np.ndarray) -> "Prediction":
        ordered = np.maximum(0.0, np.sort(quantiles, axis=-1))
        return cls(ordered[..., 1], ordered, np.clip(probability, 0.0, 1.0))


@dataclass
class Climatology:
    table: pd.DataFrame

    @classmethod
    def fit(cls, frame: pd.DataFrame) -> "Climatology":
        daily = frame.assign(calendar_day=calendar_slots(frame["date"].to_numpy()))
        rain = daily["rain_observed_mm"]
        daily["heavy"] = rain.ge(HEAVY_MM).astype(float).where(rain.notna())
        variables = [*BASE_VARIABLES, "heavy"]
        index = pd.MultiIndex.from_product(
            [sorted(frame["district_id"].unique()), list(range(366))],
            names=["district_id", "calendar_day"],
        )
        grouped = daily.groupby(["district_id", "calendar_day"], sort=True)
        typical = grouped[variables].mean().reindex(index)
        bounds = grouped["rain_observed_mm"].quantile(QUANTILES).unstack()
        bounds.columns = ["low", "median", "high"]
        typical = typical.join(bounds)
        # Fill rare missing calendar slots with the nearest observed day of the same district.
        # An entirely unobserved district stays missing.
        typical = typical.groupby(level=0, group_keys=False).transform(
            lambda values: values.interpolate(limit_direction="both")
        )
        return cls(typical)

    def lookup(self, district: np.ndarray, dates: np.ndarray) -> pd.DataFrame:
        index = pd.MultiIndex.from_arrays([district, calendar_slots(dates)])
        return self.table.reindex(index)

    def predict(self, samples: Samples) -> Prediction:
        n = len(samples.rows)
        table = self.lookup(np.repeat(samples.district, len(LEADS)), samples.valid.ravel())
        return Prediction(
            table["rain_observed_mm"].to_numpy().reshape(n, len(LEADS)),
            table[["low", "median", "high"]].to_numpy().reshape(n, len(LEADS), -1),
            table["heavy"].to_numpy().reshape(n, len(LEADS)),
        )


def _numeric_features(frame: pd.DataFrame, climate: Climatology) -> pd.DataFrame:
    """Only an explicit allowlist can reach a model, even when input files grow."""
    base = frame.reindex(columns=NUMERIC).astype(float)
    lookup = climate.lookup(frame["district_id"].to_numpy(), frame["date"].to_numpy())
    for variable, name in BASE_VARIABLES.items():
        benchmark = lookup[variable].to_numpy()
        base[f"{name}_climatology"] = benchmark
        base[f"{name}_anomaly"] = base[variable] - benchmark
    for variable in ("rain_observed_mm", "tmax_c", "tmin_c", "neighbor_rain_mean_mm"):
        base[f"{variable}_missing"] = base[variable].isna().astype(float)
    phases = frame["phase"].where(frame["phase"].isin(PHASE_NAMES), "unknown")
    for phase in PHASE_NAMES:
        base[f"phase_{phase}"] = phases.eq(phase).astype(float)
    return base


@dataclass
class Preprocessor:
    climate: Climatology
    means: pd.Series
    scales: pd.Series

    @classmethod
    def fit(cls, training: pd.DataFrame) -> "Preprocessor":
        climate = Climatology.fit(training)
        inputs = _numeric_features(training, climate)
        return cls(climate, inputs.mean().fillna(0.0), inputs.std(ddof=0).replace(0, 1).fillna(1.0))

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        features = _numeric_features(frame, self.climate)
        return ((features - self.means) / self.scales).fillna(0.0).to_numpy(dtype=np.float32)


@dataclass
class Persistence:
    residuals: np.ndarray
    offsets: np.ndarray

    @classmethod
    def fit(cls, training: Samples) -> "Persistence":
        values = training.actual - training.last_rain[:, None]
        return cls(np.sort(values, axis=0), np.quantile(values, QUANTILES, axis=0).T)

    def predict(self, samples: Samples) -> Prediction:
        point = np.broadcast_to(samples.last_rain[:, None], (len(samples.rows), len(LEADS)))
        quantiles = np.maximum(0.0, point[..., None] + self.offsets)
        probability = np.column_stack(
            [
                1
                - np.searchsorted(residuals, HEAVY_MM - samples.last_rain, side="left")
                / len(residuals)
                for residuals in self.residuals.T
            ]
        )
        return Prediction(point, quantiles, probability)
