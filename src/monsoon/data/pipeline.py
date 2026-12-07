"""Run historical preprocessing and publish versioned artifacts."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import pandas as pd

from monsoon.config import DataConfig
from monsoon.data.aggregation import DistrictAggregator, load_catalog, neighbors
from monsoon.data.features import KEYS, build_features
from monsoon.data.sources import TEMPERATURE, ImdSource, SourceError, Variable

LOG = logging.getLogger(__name__)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def quality_records(rows: pd.DataFrame, variables: list[Variable]) -> list[dict[str, Any]]:
    report_rows = rows.assign(year=rows["date"].dt.year)
    records: list[dict[str, Any]] = []
    for (district, year), group in report_rows.groupby(["district_id", "year"], sort=True):
        for variable in variables:
            if variable in group:
                missing = int(group[variable].isna().sum())
                flagged = int(group[f"{variable}_flagged_cells"].sum())
                counts = group[f"{variable}_cells"].dropna()
                cells = int(counts.iloc[0]) if not counts.empty else None
            else:
                missing, flagged, cells = len(group), 0, None
            records.append(
                {
                    "district_id": district,
                    "year": int(year),
                    "variable": variable,
                    "requested_days": len(group),
                    "missing_days": missing,
                    "missing_pct": round(100 * missing / len(group), 2),
                    "flagged_cell_days": flagged,
                    "grid_cells": cells,
                }
            )
    return records


def write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def write_quality(folder: Path, manifest: dict[str, Any], records: list[dict[str, Any]]) -> None:
    write_json(folder / "quality.json", {**manifest, "district_year_quality": records})
    start, end = manifest["years"]
    states = ", ".join(manifest["states"])
    lines = [
        "# IMD data quality",
        "",
        f"Run `{manifest['run_id']}` covers {start}–{end} for {states}.",
        "",
        "Missing includes districts with too few valid grid cells. "
        "Percentages describe observed values before interpolation. "
        "A dash indicates an unavailable variable-year.",
        "",
    ]
    for message in manifest["warnings"]:
        lines.append(f"- {message}")
    lines += [
        "",
        "| District | Year | Variable | Missing days | Missing % | Flagged cell-days | Cells |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for row in records:
        cells = "—" if row["grid_cells"] is None else row["grid_cells"]
        lines.append(
            f"| {row['district_id']} | {row['year']} | {row['variable']} | "
            f"{row['missing_days']}/{row['requested_days']} | {row['missing_pct']:.2f} | "
            f"{row['flagged_cell_days']} | {cells} |"
        )
    (folder / "quality.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_data(
    config: DataConfig,
    config_path: Path,
    states: list[str],
    *,
    download: bool = False,
) -> dict[str, Any]:
    paths, study = config.paths, config.study
    if study.start_year > study.train_end_year:
        raise ValueError("Set --train-end-year within or after the requested data range")
    catalog = load_catalog(paths.boundaries, paths.district_names, config.boundaries)
    selected = catalog.select(states)
    selected_ids = {district.id for district in selected}
    adjacency = neighbors(catalog.districts)
    # Read neighboring states too so a district gets the same spatial context in
    # a pilot run as it does in an all-India run.
    support_ids = selected_ids.union(*(adjacency[district] for district in selected_ids))
    support = [district for district in catalog.districts if district.id in support_ids]
    rain_aggregator = DistrictAggregator(support, config.quality)
    temp_aggregator = DistrictAggregator(selected, config.quality)
    source = ImdSource(paths.raw, config.imd, download=download)
    variables: list[Variable] = ["rain"]
    variables.extend(name for name in TEMPERATURE if name in source.capabilities().variables)
    warnings = list(catalog.unmatched)
    inputs = {
        "config": sha256(config_path),
        "boundaries": sha256(paths.boundaries),
        "district_names": sha256(paths.district_names),
    }
    annual = []
    for year in range(study.start_year, study.end_year + 1):
        LOG.info("Processing IMD %d", year)
        rain = source.load_year("rain", year)
        inputs[f"rain/{year}"] = sha256(rain.path)
        year_rows = rain_aggregator.aggregate(rain.values, "rain")
        del rain
        for variable in variables[1:]:
            try:
                temp = source.load_year(variable, year)
            except SourceError as exc:
                LOG.warning("%s unavailable for %s: %s", variable, year, exc)
                warnings.append(f"{variable} {year} unavailable")
                continue
            inputs[f"{variable}/{year}"] = sha256(temp.path)
            table = temp_aggregator.aggregate(temp.values, variable)
            year_rows = year_rows.merge(table, on=KEYS, how="left", validate="one_to_one")
        annual.append(year_rows)
    observations = pd.concat(annual, ignore_index=True)
    pilot = observations.loc[observations["district_id"].isin(selected_ids)]
    if not pilot["rain"].notna().any():
        raise ValueError("The selected districts contain no usable rainfall observations")
    features = build_features(observations, study, config.quality, adjacency, selected_ids)
    timestamp = datetime.now(UTC)
    run_id = timestamp.strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    records = quality_records(pilot, variables)
    aggregation = {
        "rain": "district grid centers, weighted by cosine of latitude",
        "temperature": "district footprint overlap, weighted by cosine of latitude",
    }
    reproducibility = {
        "inputs": inputs,
        "aggregation": aggregation,
        "study": study.model_dump(),
        "districts": sorted(selected_ids),
        "variables_requested": variables,
        "quality": config.quality.model_dump(),
        "imd": config.imd.model_dump(),
    }
    manifest = {
        "run_id": run_id,
        "created_at": timestamp.isoformat(),
        "data_source": "IMD",
        "provisional": False,
        "years": [study.start_year, study.end_year],
        "train_end_year": study.train_end_year,
        "validation_end_year": study.validation_end_year,
        "states": sorted({district.state for district in selected}),
        "variables_requested": variables,
        "variables_available": [
            variable
            for variable in variables
            if any(key.startswith(f"{variable}/") for key in inputs)
        ],
        "observations": len(pilot),
        "district_count": len(selected),
        "aggregation": aggregation,
        "input_sha256": inputs,
        "data_sha256": hashlib.sha256(
            json.dumps(reproducibility, sort_keys=True).encode()
        ).hexdigest(),
        "applied_name_aliases": catalog.aliases_applied,
        "warnings": warnings,
    }
    for folder in (paths.processed, paths.reports):
        folder.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(prefix=".staging-", dir=paths.processed) as temp_path,
        TemporaryDirectory(prefix=".staging-", dir=paths.reports) as report_path,
    ):
        stage, report = Path(temp_path), Path(report_path)
        artifacts, quality = stage / run_id, report / run_id
        artifacts.mkdir()
        quality.mkdir()
        pilot.sort_values(["district_id", "date"]).to_parquet(
            artifacts / "district_daily.parquet", index=False
        )
        features.rows.to_parquet(artifacts / "features.parquet", index=False)
        features.climatology.to_parquet(artifacts / "climatology.parquet", index=False)
        write_json(artifacts / "scaler.json", features.scaler)
        write_json(artifacts / "manifest.json", manifest)
        write_quality(quality, manifest, records)
        quality.rename(paths.reports / run_id)
        artifacts.rename(paths.processed / run_id)
    return manifest
