"""Validate historical date anchors and optional atmospheric observations."""

import csv
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field

from monsoon.config import ConfigModel
from monsoon.detection.rules import Atmosphere


class ReferenceOnset(ConfigModel):
    region: str
    onset_date: date
    source_url: str


def load_references(path: Path) -> dict[tuple[str, int], ReferenceOnset]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        result = {}
        for row in csv.DictReader(file):
            reference = ReferenceOnset.model_validate(row)
            host = urlsplit(reference.source_url)
            if host.scheme != "https" or not (
                host.hostname
                and (
                    host.hostname.endswith(".imd.gov.in")
                    or host.hostname in {"imd.gov.in", "imdpune.gov.in"}
                    or host.hostname.endswith(".imdpune.gov.in")
                )
            ):
                raise ValueError(
                    f"An official IMD HTTPS source is required: {reference.source_url}"
                )
            key = (reference.region, reference.onset_date.year)
            if key in result:
                raise ValueError(f"Duplicate onset reference for {key}")
            result[key] = reference
    return result


class AtmosphericReading(ConfigModel):
    region: str
    date: date
    wind_top_hpa: float | None = Field(default=None, gt=0, le=1000)
    u850_knots: float | None = None
    olr_w_m2: float | None = Field(default=None, gt=0)


def load_atmosphere(path: Path | None) -> dict[tuple[str, date], Atmosphere]:
    if path is None:
        return {}
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            reading = AtmosphericReading.model_validate(
                {name: value if value != "" else None for name, value in row.items()}
            )
            key = reading.region, reading.date
            if key in result:
                raise ValueError(f"Duplicate atmospheric observation for {key}")
            result[key] = Atmosphere(reading.wind_top_hpa, reading.u850_knots, reading.olr_w_m2)
    return result
