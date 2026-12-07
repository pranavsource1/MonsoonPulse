"""Calculate onset persistence and regional rainfall from the native IMD grid."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import xarray as xr
from numpy.typing import NDArray
from shapely import box, intersects_xy
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from monsoon.data.aggregation import Catalog, District, name_key
from monsoon.data.pipeline import sha256
from monsoon.data.sources import DataSource
from monsoon.detection.config import DetectionSettings


@dataclass(frozen=True)
class Region:
    name: str
    geometry: BaseGeometry
    activity_geometry: BaseGeometry


def select_regions(
    catalog: Catalog, names: list[str], settings: DetectionSettings
) -> dict[str, Region]:
    by_state: dict[str, list[District]] = {}
    for district in catalog.districts:
        state_slug = district.id.split("/")[0]
        by_state.setdefault(state_slug, []).append(district)
    by_district = {district.id: district for district in catalog.districts}
    keys = (
        ["all"]
        if names == ["all"]
        else [
            "/".join(name_key(part).replace(" ", "-") for part in name.split("/")) for name in names
        ]
    )
    if keys == ["all"]:
        keys = sorted(by_state)
    regions = {}
    for key in dict.fromkeys(keys):
        state = by_state.get(key)
        if key == "india":
            geometry = unary_union([district.geometry for district in catalog.districts])
            activity = geometry.intersection(box(*settings.core_box))
            regions[key] = Region("India", geometry, activity)
        elif state:
            geometry = unary_union([district.geometry for district in state])
            regions[key] = Region(state[0].state, geometry, geometry)
        elif key in by_district:
            district = by_district[key]
            regions[key] = Region(district.name, district.geometry, district.geometry)
        else:
            raise ValueError(f"Unknown detection region: {key}")
    return regions


def mask_indices(grid: xr.DataArray, polygon: BaseGeometry) -> NDArray[np.intp]:
    x, y = np.meshgrid(grid.lon.values, grid.lat.values)
    return np.flatnonzero(intersects_xy(polygon, x, y))


def coverage_mean(
    values: NDArray[np.float64], weights: NDArray[np.float64], threshold: float
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    valid = np.isfinite(values) & (values >= 0)
    coverage = valid.sum(axis=1) / max(1, values.shape[1])
    divisor = valid @ weights
    weighted = np.where(valid, values, 0) @ weights
    mean = np.divide(
        weighted,
        divisor,
        out=np.full(len(values), np.nan),
        where=(divisor > 0) & (coverage >= threshold),
    )
    return mean, coverage


def daily_indicators(
    grid: xr.DataArray,
    indices: NDArray[np.intp],
    activity_indices: NDArray[np.intp],
    settings: DetectionSettings,
) -> pd.DataFrame:
    date = pd.DatetimeIndex(grid.time.values, name="date")
    flat = grid.values.reshape(len(date), -1)
    weights = np.repeat(np.cos(np.deg2rad(grid.lat.values)), grid.sizes["lon"])
    values = flat[:, indices]
    rain, coverage = coverage_mean(values, weights[indices], settings.min_grid_coverage)
    core = rain
    if activity_indices is not indices:
        core, _ = coverage_mean(
            flat[:, activity_indices], weights[activity_indices], settings.min_grid_coverage
        )

    # Count wet grid centers that were observed and wet on both days.
    # The denominator is the cells with valid rain on both days.
    valid = np.isfinite(values) & (values >= 0)
    over_threshold = valid & (values >= settings.wet_mm)
    common = (valid[1:] & valid[:-1]).sum(axis=1)
    common_wet = (over_threshold[1:] & over_threshold[:-1]).sum(axis=1)
    fraction = np.divide(common_wet, common, out=np.full(len(common), np.nan), where=common > 0)
    return pd.DataFrame(
        {
            "rain_mm": rain,
            "activity_rain_mm": core,
            "rain_coverage": coverage,
            "pair_coverage": np.r_[0.0, common / max(1, len(indices))],
            "wet_pair_fraction": np.r_[np.nan, fraction],
        },
        index=date,
    )


def collect_evidence(
    source: DataSource, years: range, regions: dict[str, Region], settings: DetectionSettings
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    annual: dict[str, list[pd.DataFrame]] = {key: [] for key in regions}
    cache: dict[
        tuple[tuple[float, ...], tuple[float, ...]],
        dict[str, tuple[NDArray[np.intp], NDArray[np.intp]]],
    ] = {}
    hashes = {}
    for year in years:
        loaded = source.load_year("rain", year)
        hashes[str(year)] = sha256(loaded.path)
        grid = loaded.values
        grid_key = (tuple(grid.lat.values), tuple(grid.lon.values))
        if grid_key not in cache:
            masks = {}
            for key, region in regions.items():
                mask = mask_indices(grid, region.geometry)
                activity = (
                    mask
                    if region.geometry is region.activity_geometry
                    else mask_indices(grid, region.activity_geometry)
                )
                masks[key] = mask, activity
            cache[grid_key] = masks
        for key, (mask, activity) in cache[grid_key].items():
            annual[key].append(daily_indicators(grid, mask, activity, settings))
    return {key: pd.concat(tables) for key, tables in annual.items()}, hashes
