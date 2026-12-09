"""District catalog and spatial aggregation of native IMD grids."""

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml
from numpy.typing import NDArray
from shapely import STRtree, area, box, intersection, intersects_xy, make_valid
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from monsoon.config import Boundaries, Quality
from monsoon.data.sources import Variable

LOG = logging.getLogger(__name__)


def name_key(name: str) -> str:
    text = unicodedata.normalize("NFKC", name).casefold()
    return re.sub(r"[\W_]+", " ", text).strip()


@dataclass(frozen=True)
class District:
    id: str
    state: str
    name: str
    geometry: BaseGeometry


@dataclass
class Catalog:
    districts: list[District]
    unmatched: list[str]
    aliases_applied: list[str]
    state_aliases: dict[str, str]

    def select(self, states: list[str]) -> list[District]:
        if len(states) == 1 and name_key(states[0]) == "all":
            return self.districts
        wanted = {name_key(self.state_aliases.get(name_key(state), state)) for state in states}
        present = {name_key(district.state) for district in self.districts}
        if missing := wanted - present:
            raise ValueError(f"No districts in the boundary file for: {', '.join(sorted(missing))}")
        return [district for district in self.districts if name_key(district.state) in wanted]


def load_catalog(boundaries: Path, names: Path, settings: Boundaries) -> Catalog:
    if not boundaries.is_file():
        raise ValueError(f"District boundary file is missing: {boundaries}. See data/README.md.")
    aliases = yaml.safe_load(names.read_text(encoding="utf-8")) or {}
    state_aliases = {name_key(key): value for key, value in aliases.get("states", {}).items()}
    district_aliases = {
        name_key(state): {name_key(key): value for key, value in table.items()}
        for state, table in aliases.get("districts", {}).items()
    }
    normalized = {name_key(st): st for st in state_aliases.values()}
    geojson = json.loads(boundaries.read_text(encoding="utf-8-sig"))
    if geojson.get("type") != "FeatureCollection":
        raise ValueError("Boundaries must be a GeoJSON FeatureCollection")
    crs = geojson.get("crs")
    if crs:
        crs_name = crs.get("properties", {}).get("name", "").upper()
        if not crs_name.endswith(("4326", ":CRS84")):
            raise ValueError(f"Expected WGS84 boundaries, found {crs_name}")
    districts: dict[str, District] = {}
    unmatched = []
    applied = []
    for number, feature in enumerate(geojson.get("features", []), 1):
        properties = feature.get("properties") or {}
        raw_state = str(properties.get(settings.state_property) or "").strip()
        raw_district = str(properties.get(settings.district_property) or "").strip()
        geometry = feature.get("geometry")
        if not name_key(raw_state) or not name_key(raw_district) or not geometry:
            unmatched.append(f"Feature {number}: missing state, district or geometry")
            continue
        polygon = shape(geometry)
        if not polygon.is_valid:
            polygon = make_valid(polygon)
        if polygon.geom_type == "GeometryCollection":
            polygon = unary_union(
                [part for part in polygon.geoms if part.geom_type in {"Polygon", "MultiPolygon"}]
            )
        if polygon.is_empty or polygon.geom_type not in {"Polygon", "MultiPolygon"}:
            unmatched.append(f"Feature {number}: {raw_state}/{raw_district} has no usable polygon")
            continue
        bounds = polygon.bounds
        if not (-180 <= bounds[0] <= bounds[2] <= 180 and -90 <= bounds[1] <= bounds[3] <= 90):
            raise ValueError(f"Feature {number} has coordinates outside WGS84 bounds")
        state = state_aliases.get(name_key(raw_state), raw_state)
        state = normalized.get(name_key(state), state)
        district = district_aliases.get(name_key(state), {}).get(
            name_key(raw_district), raw_district
        )
        if (state, district) != (raw_state, raw_district):
            applied.append(f"{raw_state}/{raw_district} -> {state}/{district}")
        key = f"{name_key(state).replace(' ', '-')}/{name_key(district).replace(' ', '-')}"
        if key in districts:
            first = districts[key]
            polygon = unary_union([first.geometry, polygon])
            district, state = first.name, first.state
        districts[key] = District(key, state, district, polygon)
    for problem in unmatched:
        LOG.warning("Unmatched boundary: %s", problem)
    if not districts:
        raise ValueError("No usable named district polygons. Check the configured property names.")
    return Catalog([districts[key] for key in sorted(districts)], unmatched, applied, state_aliases)


def neighbors(
    districts: list[District], *, for_districts: set[str] | None = None
) -> dict[str, list[str]]:
    """Require a shared edge; a single corner or a coastline gap does not count."""
    geometries = [district.geometry for district in districts]
    tree = STRtree(geometries)
    result = {}
    for district, polygon in zip(districts, geometries, strict=True):
        if for_districts is not None and district.id not in for_districts:
            continue
        result[district.id] = sorted(
            districts[index].id
            for index in tree.query(polygon, predicate="intersects")
            if districts[index].id != district.id
            and polygon.boundary.intersection(geometries[index].boundary).length > 0
        )
    return result


def cell_edges(centers: NDArray[np.float64]) -> NDArray[np.float64]:
    """Recover edges from ordered grid centers, using native spacing for a single cell."""
    if len(centers) == 1:
        return np.array([centers[0] - 0.5, centers[0] + 0.5])
    distances = np.diff(centers) / 2
    return np.r_[centers[0] - distances[0], centers[:-1] + distances, centers[-1] + distances[-1]]


class DistrictAggregator:
    def __init__(self, districts: list[District], quality: Quality) -> None:
        self.districts = districts
        self.quality = quality
        self._masks: dict[
            tuple[bool, tuple[float, ...], tuple[float, ...]],
            list[tuple[NDArray[np.intp], NDArray[np.float64]]],
        ] = {}

    def _temperature_masks(
        self, lat: NDArray[np.float64], lon: NDArray[np.float64]
    ) -> list[tuple[NDArray[np.intp], NDArray[np.float64]]]:
        x_edges = cell_edges(lon)
        y_edges = cell_edges(lat)
        left, bottom = np.meshgrid(x_edges[:-1], y_edges[:-1])
        right, top = np.meshgrid(x_edges[1:], y_edges[1:])
        cells = box(left.ravel(), bottom.ravel(), right.ravel(), top.ravel())
        tree = STRtree(cells)
        latitudes = np.repeat(lat, len(lon))
        masks = []
        for district in self.districts:
            indices = np.sort(tree.query(district.geometry, predicate="intersects"))
            overlaps = area(intersection(cells[indices], district.geometry))
            keep = overlaps > 0
            indices = indices[keep]
            weights = overlaps[keep] * np.cos(np.deg2rad(latitudes[indices]))
            masks.append((indices, weights))
        return masks

    def aggregate(self, grid: xr.DataArray, variable: Variable) -> pd.DataFrame:
        lat, lon = grid.lat.values, grid.lon.values
        is_rain = variable == "rain"
        key = (is_rain, tuple(lat), tuple(lon))
        if key not in self._masks:
            if is_rain:
                x, y = np.meshgrid(lon, lat)
                grid_weights = np.broadcast_to(np.cos(np.deg2rad(lat))[:, None], x.shape).ravel()
                masks = []
                for district in self.districts:
                    indices = np.flatnonzero(intersects_xy(district.geometry, x, y))
                    masks.append((indices, grid_weights[indices]))
                self._masks[key] = masks
            else:
                self._masks[key] = self._temperature_masks(lat, lon)
        raw = grid.values.reshape(len(grid.time), -1)
        lower, upper = (0, self.quality.suspect_rain_mm) if is_rain else (-90, 65)
        results = []
        for district, (indices, weights) in zip(self.districts, self._masks[key], strict=True):
            values = raw[:, indices]
            finite = np.isfinite(values)
            flagged = finite & ((values < lower) | (values > upper))
            # Rain below zero is impossible. Keep high rainfall for review and analysis.
            valid = finite & (values >= 0) if is_rain else finite & ~flagged
            total_grid = len(indices)
            valid_grid = valid.sum(axis=1)
            divisor = valid @ weights
            available = valid_grid if is_rain else divisor
            total = total_grid if is_rain else weights.sum()
            keep = (available >= total * self.quality.min_grid_fraction) & (divisor > 0)
            weighted = np.where(valid, values, 0) @ weights
            mean = np.divide(weighted, divisor, out=np.full(len(raw), np.nan), where=keep)
            results.append(
                pd.DataFrame(
                    {
                        "date": grid.time.values,
                        "district_id": district.id,
                        "state": district.state,
                        "district": district.name,
                        variable: mean,
                        f"{variable}_cells": total_grid,
                        f"{variable}_valid_cells": valid_grid,
                        f"{variable}_flagged_cells": flagged.sum(axis=1),
                    }
                )
            )
        return pd.concat(results, ignore_index=True)
