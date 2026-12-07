"""Build daily forecast predictors evaluated as of the end of each issue day."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from monsoon.config import Quality, Study

KEYS = ["date", "district_id", "state", "district"]
WINDOWS = (3, 7, 15)


@dataclass(frozen=True)
class FeatureBundle:
    rows: pd.DataFrame
    climatology: pd.DataFrame
    scaler: dict[str, dict[str, float]]


def rainfall_history(rain: pd.Series, max_gap: int) -> NDArray[np.float64]:
    """Return [issue day, age in days] with interpolation delayed to the right anchor."""
    values = rain.to_numpy(dtype=float, copy=True)
    positions = np.arange(len(values))
    available = positions.copy()
    anchors = np.flatnonzero(np.isfinite(values))
    for left, right in zip(anchors[:-1], anchors[1:], strict=True):
        if 1 < right - left <= max_gap + 1:
            gap = slice(left + 1, right)
            values[gap] = np.interp(positions[gap], [left, right], values[[left, right]])
            available[gap] = right
    history = np.full((len(values), max(WINDOWS)), np.nan)
    for offset in range(min(len(values), history.shape[1])):
        original = positions[offset:] - offset
        history[offset:, offset] = np.where(
            available[original] <= positions[offset:], values[original], np.nan
        )
    return history


def _district_features(
    district: pd.DataFrame, observed: list[str], quality: Quality
) -> pd.DataFrame:
    rain = district["rain"]
    features = district[KEYS].copy()
    features["rain_observed_mm"] = rain
    history = rainfall_history(rain, quality.max_short_gap_days)
    for lag in range(1, 8):
        features[f"rain_lag_{lag}d_mm"] = history[:, lag]
    for days in WINDOWS:
        window = history[:, :days]
        features[f"rain_sum_{days}d_mm"] = window.sum(axis=1)
        features[f"rain_max_{days}d_mm"] = window.max(axis=1)
    dry = rain.lt(quality.dry_day_mm) & rain.notna()
    features["dry_spell_days"] = (
        dry.astype(int).groupby((~dry).cumsum()).cumsum().where(rain.notna())
    )
    for variable in observed:
        if variable != "rain":
            features[f"{variable}_c"] = district[variable]
    return features


def build_issue_features(
    observations: pd.DataFrame, quality: Quality, neighbors: dict[str, list[str]]
) -> pd.DataFrame:
    """Build causal feature rows without fitting climatology or a scaler."""
    observations = observations.sort_values(["district_id", "date"])
    if observations.empty or observations.duplicated(["district_id", "date"]).any():
        raise ValueError("Expected one observation per district and date")
    master_dates = pd.date_range(observations["date"].min(), observations["date"].max(), freq="D")
    groups = list(observations.groupby("district_id", sort=False))
    for district_id, district in groups:
        if not pd.DatetimeIndex(district["date"]).equals(master_dates):
            raise ValueError(f"Daily series is not continuous for {district_id}")
    observed = [name for name in ("rain", "tmax", "tmin") if name in observations.columns]
    rows = pd.concat(
        [_district_features(district, observed, quality) for _, district in groups],
        ignore_index=True,
    )
    dates = rows["date"].dt
    rows["month"] = dates.month
    rows["month_day"] = dates.strftime("%m-%d")
    angle = 2 * np.pi * (dates.dayofyear - 1) / np.where(dates.is_leap_year, 366, 365)
    rows["doy_sin"] = np.sin(angle)
    rows["doy_cos"] = np.cos(angle)
    rows["jjas"] = rows["month"].between(6, 9)
    rows["season_window"] = rows["month_day"].between("05-15", "11-30")
    pivot = rows.pivot(index="date", columns="district_id", values="rain_observed_mm")
    spatial = pd.concat(
        {
            district: pivot.reindex(columns=neighbors.get(district, [])).mean(axis=1)
            for district in pivot.columns
        },
        names=["district_id", "date"],
    )
    rows = rows.join(spatial.rename("neighbor_rain_mean_mm"), on=["district_id", "date"])
    return rows


def build_features(
    observations: pd.DataFrame,
    study: Study,
    quality: Quality,
    neighbors: dict[str, list[str]],
    district_ids: set[str] | None = None,
) -> FeatureBundle:
    rows = build_issue_features(observations, quality, neighbors)
    observed = [name for name in ("rain", "tmax", "tmin") if name in observations.columns]
    dates = observations["date"].dt
    month_day = dates.strftime("%m-%d")
    train_mask = dates.year.le(study.train_end_year)
    training = observations.loc[train_mask, ["district_id", *observed]].copy()
    if training.empty or not training["rain"].notna().any():
        raise ValueError("Feature fitting requires observed rainfall in the training period")
    training["month_day"] = month_day.loc[train_mask]
    climatology = training.groupby(["district_id", "month_day"])[observed].mean().reset_index()
    climatology = climatology.rename(columns={name: f"{name}_climatology" for name in observed})
    years = rows["date"].dt.year
    rows["split"] = np.select(
        [years.le(study.train_end_year), years.le(study.validation_end_year)],
        ["train", "validation"],
        default="test",
    )
    rows = rows.merge(
        climatology, on=["district_id", "month_day"], how="left", validate="many_to_one"
    )
    for name in observed:
        column = "rain_observed_mm" if name == "rain" else f"{name}_c"
        unit = "mm" if name == "rain" else "c"
        rows[f"{name}_anomaly_{unit}"] = rows[column] - rows[f"{name}_climatology"]
    if district_ids is not None:
        rows = rows.loc[rows["district_id"].isin(district_ids)].reset_index(drop=True)
        climatology = climatology.loc[climatology["district_id"].isin(district_ids)]
    numeric = [
        str(name)
        for name in rows.select_dtypes(include="number").columns
        if not str(name).endswith("_climatology")
    ]
    train_values = rows.loc[rows["split"].eq("train"), numeric]
    scaler = {
        name: {"mean": float(series.mean()), "scale": float(series.std(ddof=0)) or 1.0}
        for name in numeric
        if not (series := train_values[name].dropna()).empty
    }
    return FeatureBundle(rows, climatology, scaler)
