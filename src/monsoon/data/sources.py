"""Contract for weather sources, with historical IMD as the primary adapter."""

import logging
import subprocess
import sys
from calendar import isleap
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Protocol, cast

import numpy as np
import pandas as pd
import xarray as xr

from monsoon.config import Imd

Variable = Literal["rain", "tmax", "tmin"]
TEMPERATURE: tuple[Variable, Variable] = ("tmax", "tmin")
GRD_NAMES = {
    "rain": "{year}.grd",
    "tmax": "{year}.GRD",
    "tmin": "{year}.GRD",
}
OFFICIAL_NAMES = {
    "rain": "Rainfall_ind{year}_rfp25.grd",
    "tmax": "Maxtemp_MaxT_{year}.GRD",
    "tmin": "Mintemp_MinT_{year}.GRD",
}
LOG = logging.getLogger(__name__)


class SourceError(RuntimeError):
    """An input was missing, unavailable, or failed validation."""


@dataclass(frozen=True)
class Capabilities:
    variables: frozenset[str]
    historical: bool
    provisional: bool


@dataclass(frozen=True)
class GridYear:
    values: xr.DataArray
    path: Path


class DataSource(Protocol):
    def capabilities(self) -> Capabilities: ...

    def load_year(self, variable: Variable, year: int) -> GridYear: ...


def binary_size(variable: Variable, year: int) -> int:
    rows, cols = (129, 135) if variable == "rain" else (31, 31)
    return (365 + isleap(year)) * rows * cols * 4


class ImdSource:
    def __init__(self, raw: Path, settings: Imd, *, download: bool = False) -> None:
        self.raw = raw
        self.settings = settings
        self.download = download

    def capabilities(self) -> Capabilities:
        variables = frozenset(
            {"rain", *TEMPERATURE} if self.settings.include_temperature else {"rain"}
        )
        return Capabilities(variables, historical=True, provisional=False)

    def load_year(self, variable: Variable, year: int) -> GridYear:
        folder = self.raw / variable
        nc = folder / f"{year}.nc"
        standard = folder / GRD_NAMES[variable].format(year=year)
        official = folder / OFFICIAL_NAMES[variable].format(year=year)
        for path in (nc, standard, official):
            if path.is_file():
                return self._read(variable, year, path)
        if not self.download:
            raise SourceError(f"Missing {variable} {year}. Place an IMD file in {folder}.")
        return self._download(variable, year, standard)

    def _read(self, variable: Variable, year: int, path: Path) -> GridYear:
        try:
            if path.suffix.lower() == ".nc":
                with path.open("rb") as file:
                    classic = file.read(3) == b"CDF"
                engine = "scipy" if classic else "h5netcdf"
                with xr.open_dataset(path, engine=engine) as dataset:
                    values = self._normalize(dataset, variable, year).load()
            else:
                from imdlib import open_data

                if path.stat().st_size != binary_size(variable, year):
                    raise ValueError(
                        "Unexpected IMD binary file size for the requested year and grid"
                    )
                canonical = GRD_NAMES[variable].format(year=year)
                convention = "yearwise" if path.name.casefold() == canonical.casefold() else None
                # open_data selects the filename itself based on its conventions.
                data = open_data(variable, year, year, convention, str(path.parent.parent))
                values = self._normalize(data.get_xarray(), variable, year)
        except Exception as exc:
            raise SourceError(f"Cannot read {variable} {year} from {path}: {exc}") from exc
        return GridYear(values, path)

    def _download(self, variable: Variable, year: int, target: Path) -> GridYear:
        self.raw.mkdir(parents=True, exist_ok=True)
        # imdlib's legacy downloader has no timeout. Isolate it and publish only
        # a complete, parsed file so an interrupted download cannot poison the cache.
        code = (
            "import imdlib,sys; "
            "result=imdlib.get_data(sys.argv[1],int(sys.argv[2]),"
            "fn_format='yearwise',file_dir=sys.argv[3]); "
            "sys.exit(result is None)"
        )
        try:
            with TemporaryDirectory(prefix="imd-", dir=self.raw) as tmp:
                LOG.info("Downloading IMD %s %s", variable, year)
                job = subprocess.run(
                    [sys.executable, "-c", code, variable, str(year), tmp],
                    capture_output=True,
                    text=True,
                    timeout=self.settings.download_timeout_seconds,
                    check=False,
                )
                candidate = Path(tmp) / variable / target.name
                if job.returncode != 0 or not candidate.is_file():
                    detail = (job.stderr or job.stdout).strip().splitlines()
                    raise SourceError(detail[-1] if detail else "missing or invalid binary file")
                grid = self._read(variable, year, candidate)
                target.parent.mkdir(parents=True, exist_ok=True)
                candidate.replace(target)
        except (OSError, SourceError, subprocess.TimeoutExpired) as exc:
            raise SourceError(
                f"IMD download failed for {variable} {year}: {exc}. "
                f"Download the annual file manually and place it at {target} "
                f"or {target.with_suffix('.nc')}."
            ) from exc
        return GridYear(grid.values, target)

    def _normalize(self, dataset: xr.Dataset, variable: Variable, year: int) -> xr.DataArray:
        variables = {str(name).casefold(): name for name in dataset.data_vars}
        aliases = self.settings.variable_aliases.get(variable, [])
        name = next(
            (
                variables[alias.casefold()]
                for alias in [variable, *aliases]
                if alias.casefold() in variables
            ),
            None,
        )
        if name is None:
            raise ValueError(f"No {variable} variable. Present: {list(dataset.data_vars)}")
        array = dataset[name]
        dims = {str(dim).casefold(): str(dim) for dim in array.dims}
        rename = {}
        for axis in ("time", "lat", "lon"):
            for alias in [axis, *self.settings.coordinate_aliases.get(axis, [])]:
                dim = dims.get(alias.casefold())
                if dim is not None:
                    if dim != axis:
                        rename[dim] = axis
                    break
            else:
                raise ValueError(f"Missing rectilinear {axis} dimension")
        if any(dimension not in array.coords for dimension in dims.values()):
            raise ValueError("Expected coordinates for each grid dimension")
        array = array.rename(rename).transpose("time", "lat", "lon").sortby(["time", "lat", "lon"])
        if not np.issubdtype(array.time.dtype, np.datetime64):
            raise ValueError("Expected a CF-decoded Gregorian time coordinate")
        days = pd.DatetimeIndex(array.time.values).normalize()
        expected = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        if not days.equals(expected):
            raise ValueError(f"Expected every day of {year} exactly once in the annual file")
        for axis, lower, upper in (("lat", -90, 90), ("lon", -180, 180)):
            coords = np.asarray(array[axis].values, dtype=float)
            if (
                coords.size == 0
                or not np.all(np.isfinite(coords) & (coords >= lower) & (coords <= upper))
                or len(np.unique(coords)) != len(coords)
            ):
                raise ValueError(f"Invalid WGS84 {axis} coordinates")
        units = str(array.attrs.get("units", "")).lower().strip().replace(" ", "")
        if variable == "rain":
            allowed = {"mm", "mm/day", "mm/d", "mmd-1", "mmday-1", "mmday^-1", "mmperday"}
        else:
            allowed = {"c", "°c", "degc", "celsius", "degree_celsius", "degrees_celsius"}
        if units and units not in allowed:
            raise ValueError(f"Unexpected {variable} units: {units}. Convert to mm/day or Celsius.")
        values = array.assign_coords(time=days, lat=array.lat.values, lon=array.lon.values)
        for missing in self.settings.fill_values.get(variable, []):
            values = values.where(~np.isclose(values, missing, rtol=0, atol=0.00001))
        return cast(xr.DataArray, values)
