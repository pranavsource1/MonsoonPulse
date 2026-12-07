"""Join issue-day features and construct chronological, district-aligned targets."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from monsoon.data.aggregation import name_key
from monsoon.detection.rules import Phase
from monsoon.prediction.config import LEADS

BASE_VARIABLES = {"rain_observed_mm": "rain", "tmax_c": "tmax", "tmin_c": "tmin"}
NUMERIC = [
    "rain_observed_mm",
    *(f"rain_lag_{lag}d_mm" for lag in LEADS),
    *(f"rain_{stat}_{window}d_mm" for stat in ("sum", "max") for window in (3, 7, 15)),
    "doy_sin",
    "doy_cos",
    "month",
    "neighbor_rain_mean_mm",
    "dry_spell_days",
    "tmax_c",
    "tmin_c",
    "days_since_onset",
]
PHASE_NAMES = [phase.value for phase in Phase] + ["unknown"]


def calendar_slots(values: np.ndarray) -> np.ndarray:
    dates = values.astype("datetime64[D]")
    month = dates.astype("datetime64[M]")
    month_number = month.astype(int) % 12
    starts = np.array([0, 31, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335])
    return starts[month_number] + (dates - month).astype(int)


def region_key(value: str) -> str:
    return name_key(value).replace(" ", "-")


def read_manifest(run: Path, name: str) -> dict[str, Any]:
    return json.loads((run / name).read_text(encoding="utf-8"))


def verify_inputs(data: dict[str, Any], phases: dict[str, Any]) -> None:
    if data["years"] != [phases["start_year"], phases["end_year"]]:
        raise ValueError("The preprocessing and phase runs cover different years")
    if data["validation_end_year"] != phases["validation_through_year"]:
        raise ValueError("The preprocessing and phase runs use different validation cutoffs")
    source = phases["input_sha256"]
    if data["input_sha256"]["boundaries"] != source["boundaries"]:
        raise ValueError("The preprocessing and phase runs use different district boundaries")
    for year in range(data["years"][0], data["years"][1] + 1):
        if data["input_sha256"][f"rain/{year}"] != source["rain_by_year"][str(year)]:
            raise ValueError(f"The preprocessing and phase runs use different rain data for {year}")


def load_features(
    data_run: Path, phase_run: Path, states: list[str], *, include_test: bool = False
) -> pd.DataFrame:
    data = read_manifest(data_run, "manifest.json")
    phases = read_manifest(phase_run, "metrics.json")
    verify_inputs(data, phases)
    wanted = (
        set(data["states"])
        if states == ["all"]
        else {name for name in data["states"] if region_key(name) in map(region_key, states)}
    )
    unknown = {region_key(state) for state in states} - {region_key(state) for state in wanted}
    if not wanted or (unknown and states != ["all"]):
        raise ValueError(f"States unavailable in the preprocessing run: {sorted(unknown)}")
    filters: list[tuple[str, str, Any]] = [("state", "in", sorted(wanted))]
    if not include_test:
        filters.append(("split", "in", ["train", "validation"]))
    rows = pd.read_parquet(data_run / "features.parquet", filters=filters)
    rows["region"] = rows["state"].map(region_key)
    regions = set(rows["region"])
    for region in regions:
        phase_region = phases["regions"].get(region)
        if phase_region is None or phase_region["training_through_year"] != data["train_end_year"]:
            raise ValueError(f"Run Phase 2 for {region} with the same training cutoff")
    columns = ["region", "date", "phase", "days_since_onset"]
    oof = pd.read_parquet(
        phase_run / "phase_oof.parquet",
        columns=[*columns, "fit_through_year"],
        filters=[("region", "in", sorted(regions))],
    )
    if not oof["fit_through_year"].eq(oof["date"].dt.year - 1).all():
        raise ValueError("Phase training features must come from earlier-year fits")
    if oof["date"].dt.year.gt(data["train_end_year"]).any():
        raise ValueError("Unexpected validation or test observations in the phase OOF data")
    splits = ["validation", "test"] if include_test else ["validation"]
    held_out = pd.read_parquet(
        phase_run / "phases.parquet",
        columns=columns,
        filters=[("split", "in", splits), ("region", "in", sorted(regions))],
    )
    phase = pd.concat([oof[columns], held_out], ignore_index=True)
    rows = rows.merge(phase, on=["region", "date"], how="left", validate="many_to_one")
    for name in NUMERIC:
        if name not in rows:
            rows[name] = np.nan
    rows["phase"] = rows["phase"].fillna("unknown")
    rows = rows.sort_values(["district_id", "date"]).reset_index(drop=True)
    if rows.duplicated(["district_id", "date"]).any():
        raise ValueError("Forecast inputs contain duplicate district-dates")
    return rows


@dataclass(frozen=True)
class Samples:
    features: np.ndarray
    rows: np.ndarray
    district: np.ndarray
    region: np.ndarray
    issue: np.ndarray
    valid: np.ndarray
    actual: np.ndarray
    last_rain: np.ndarray
    sequence_days: int

    def sequences(self, sample_indices: np.ndarray) -> np.ndarray:
        position = self.rows[sample_indices, None] - np.arange(self.sequence_days - 1, -1, -1)
        return self.features[position]


def build_samples(
    frame: pd.DataFrame,
    features: np.ndarray,
    first_year: int,
    last_year: int,
    months: list[int],
    sequence_days: int,
    *,
    complete_targets: bool,
) -> Samples:
    dates = frame["date"].to_numpy(dtype="datetime64[D]")
    district = frame["district_id"].to_numpy()
    year = frame["date"].dt.year.to_numpy()
    rain = frame["rain_observed_mm"].to_numpy(dtype=float)
    last_seen = frame.groupby("district_id", sort=False)["rain_observed_mm"].ffill().to_numpy()
    all_rows = np.arange(len(frame))
    earliest = np.maximum(all_rows - sequence_days + 1, 0)
    same_history = (district[earliest] == district) & (
        (dates - dates[earliest]).astype(int) == sequence_days - 1
    )
    candidates = np.flatnonzero(
        same_history
        & (year >= first_year)
        & (year <= last_year)
        & np.isin(frame["date"].dt.month, months)
        & np.isfinite(last_seen)
    )
    valid = dates[candidates, None] + np.array(LEADS, dtype="timedelta64[D]")
    target_rows = np.minimum(candidates[:, None] + np.array(LEADS), len(frame) - 1)
    available = (
        (district[target_rows] == district[candidates, None])
        & (dates[target_rows] == valid)
        & (year[target_rows] >= first_year)
        & (year[target_rows] <= last_year)
    )
    actual = np.where(available, rain[target_rows], np.nan)
    clean = np.isfinite(actual)
    keep = clean.all(axis=1) if complete_targets else clean.any(axis=1)
    chosen = candidates[keep]
    return Samples(
        features,
        chosen,
        district[chosen],
        frame["region"].to_numpy()[chosen],
        dates[chosen],
        valid[keep],
        actual[keep].astype(np.float32),
        last_seen[chosen],
        sequence_days,
    )
