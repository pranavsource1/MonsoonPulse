"""Fit and run the phase detector, then publish the research artifacts."""

import argparse
import json
import logging
import os
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import joblib
import pandas as pd
from pydantic import ValidationError
from sklearn.ensemble import RandomForestClassifier

from monsoon.config import load_config
from monsoon.data.aggregation import load_catalog
from monsoon.data.pipeline import sha256, write_json
from monsoon.data.sources import ImdSource, SourceError
from monsoon.detection.classifier import (
    apply_climatology,
    apply_forest,
    apply_rules,
    fit_climatology,
    fit_forest,
    model_inputs,
    targets_for,
)
from monsoon.detection.config import DetectionSettings, load_detection_settings
from monsoon.detection.evaluation import PHASE_NAMES, onset_comparison, test_metrics
from monsoon.detection.evidence import collect_evidence, select_regions
from monsoon.detection.references import ReferenceOnset, load_atmosphere, load_references
from monsoon.detection.rules import Atmosphere, PhaseResult

LOG = logging.getLogger(__name__)
OOF_COLUMNS = ["region", "date", "phase", "mode", "days_since_onset", "fit_through_year"]


def _fit(
    region: str,
    weather: pd.DataFrame,
    train_end: int,
    settings: DetectionSettings,
    references: dict[tuple[str, int], ReferenceOnset],
    atmosphere: dict[tuple[str, date], Atmosphere],
) -> tuple[pd.DataFrame, RandomForestClassifier | None]:
    index = pd.DatetimeIndex(weather.index)
    historical = weather.loc[index.year <= train_end]
    climatology = fit_climatology(historical["activity_rain_mm"], settings.climatology_radius_days)
    standard = apply_climatology(historical, climatology)
    labels = targets_for(
        region,
        apply_rules(region, standard, settings, atmosphere),
        references,
        pd.DatetimeIndex(historical.index),
    )
    forest = fit_forest(model_inputs(standard), labels, settings.classifier)
    return climatology, forest


def expanding_phase_features(
    region: str,
    weather: pd.DataFrame,
    train_end: int,
    settings: DetectionSettings,
    references: dict[tuple[str, int], ReferenceOnset],
    atmosphere: dict[tuple[str, date], Atmosphere],
) -> pd.DataFrame:
    years = pd.DatetimeIndex(weather.index).year
    first_held_out = int(years.min()) + settings.classifier.min_prior_years
    records: list[dict[str, Any]] = []
    for year in range(first_held_out, min(train_end, int(years.max())) + 1):
        climatology, forest = _fit(region, weather, year - 1, settings, references, atmosphere)
        # Rolling rain features retain the issue day's history across December.
        end_of_fold = apply_climatology(weather.loc[years <= year], climatology)
        features = model_inputs(end_of_fold)
        holdout = end_of_fold.loc[pd.DatetimeIndex(end_of_fold.index).year == year]
        rules = apply_rules(region, holdout, settings, atmosphere)
        phases = apply_forest(features.loc[holdout.index], rules, forest, settings.classifier)
        records.extend(
            {
                "region": result.region,
                "date": pd.Timestamp(result.date),
                "phase": result.phase.value,
                "mode": result.mode.value,
                "days_since_onset": result.days_since_onset,
                "fit_through_year": year - 1,
            }
            for result in phases
        )
    return pd.DataFrame(records, columns=OOF_COLUMNS)


def _phase_table(
    standard: pd.DataFrame, results: list[PhaseResult], target: pd.Series
) -> pd.DataFrame:
    decisions = []
    for result in results:
        values = result.model_dump(mode="json", exclude={"criteria", "caveats", "tie_candidate"})
        values["criteria_json"] = json.dumps(
            [item.model_dump() for item in result.criteria], ensure_ascii=False, allow_nan=False
        )
        values["caveats_json"] = json.dumps(result.caveats, ensure_ascii=False)
        decisions.append(values)
    frame = pd.DataFrame(decisions)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.set_index("date").join(standard).assign(target_phase=target)


def run_detection(
    data_path: Path,
    settings_path: Path,
    reference_path: Path,
    atmosphere_path: Path | None,
    output: Path,
    selected: list[str] | None = None,
) -> Path:
    data = load_config(data_path, Path.cwd())
    settings = load_detection_settings(settings_path)
    study = data.study
    if study.train_end_year < study.start_year:
        raise ValueError("Detection requires historical data in the configured training period")
    catalog = load_catalog(data.paths.boundaries, data.paths.district_names, data.boundaries)
    regions = select_regions(catalog, selected or study.pilot_states, settings)
    references = load_references(reference_path)
    if atmosphere_path is not None and not settings.full_criteria.enabled:
        raise ValueError("Enable full_criteria in the detection config to use --atmosphere")
    atmosphere = load_atmosphere(atmosphere_path)
    source = ImdSource(data.paths.raw, data.imd)
    LOG.info("Reading IMD grid evidence for %s", ", ".join(regions))
    evidence, rain_hashes = collect_evidence(
        source, range(study.start_year, study.end_year + 1), regions, settings
    )
    daily, oof, comparisons, metrics, models = [], [], [], {}, {}
    for region, weather in evidence.items():
        LOG.info("Fitting %s detection and chronological training folds", regions[region].name)
        climatology, model = _fit(
            region, weather, study.train_end_year, settings, references, atmosphere
        )
        standard = apply_climatology(weather, climatology)
        rules = apply_rules(region, standard, settings, atmosphere)
        results = apply_forest(model_inputs(standard), rules, model, settings.classifier)
        index = pd.DatetimeIndex(weather.index)
        target = targets_for(region, rules, references, index)
        frame = _phase_table(standard, results, target)
        frame["split"] = "test"
        frame.loc[index.year <= study.validation_end_year, "split"] = "validation"
        frame.loc[index.year <= study.train_end_year, "split"] = "train"
        measure = test_metrics(frame, study.train_end_year, study.validation_end_year)
        overlap = onset_comparison(
            region,
            study.start_year,
            study.end_year,
            results,
            references,
            study.train_end_year,
            study.validation_end_year,
        )
        test_onsets = [row for row in overlap if row["split"] == "test"]
        paired = [row["error_days"] for row in test_onsets if row["error_days"] is not None]
        measure["test_onset_reference_years"] = sum(
            row["imd_onset"] is not None for row in test_onsets
        )
        measure["test_onset_matches_available"] = len(paired)
        measure["test_onset_mae_days"] = (
            sum(abs(value) for value in paired) / len(paired) if paired else None
        )
        measure["modes_used"] = sorted(frame["mode"].unique())
        measure["days_with_rain"] = int(frame["rain_mm"].notna().sum())
        measure["source_for_phase_metrics"] = (
            "hybrid labels: verified IMD dates anchor onset; other phases are rule derived"
            if measure["test_onset_reference_years"]
            else "rule-derived labels"
        )
        metrics[region] = measure
        daily.append(frame.reset_index())
        comparisons.extend(overlap)
        oof.append(
            expanding_phase_features(
                region, weather, study.train_end_year, settings, references, atmosphere
            )
        )
        models[region] = {"forest": model, "climatology": climatology}

    timestamp = datetime.now(UTC)
    destination = output / (timestamp.strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8])
    summary = {
        "run_id": destination.name,
        "source": "IMD historical gridded rainfall",
        "start_year": study.start_year,
        "end_year": study.end_year,
        "validation_through_year": study.validation_end_year,
        "config": settings.model_dump(mode="json"),
        "input_sha256": {
            "data_config": sha256(data_path),
            "detection_config": sha256(settings_path),
            "boundaries": sha256(data.paths.boundaries),
            "district_names": sha256(data.paths.district_names),
            "onset_reference": sha256(reference_path) if reference_path.is_file() else None,
            "atmosphere": sha256(atmosphere_path) if atmosphere_path else None,
            "rain_by_year": rain_hashes,
        },
        "regions": metrics,
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".detection-", dir=output) as temporary:
        folder = Path(temporary) / destination.name
        folder.mkdir()
        pd.concat(daily, ignore_index=True).to_parquet(folder / "phases.parquet", index=False)
        pd.concat(oof, ignore_index=True).to_parquet(folder / "phase_oof.parquet", index=False)
        pd.DataFrame(comparisons).to_csv(folder / "onset_comparison.csv", index=False)
        joblib.dump(models, folder / "detection_models.joblib")
        write_json(folder / "metrics.json", summary)
        (folder / "metrics.md").write_text(_markdown(summary), encoding="utf-8")
        folder.rename(destination)
    return destination


def _markdown(summary: dict[str, Any]) -> str:
    def metric(value: float | None) -> str:
        return "—" if value is None else f"{value:.2f}"

    lines = [
        "# Phase detection evaluation",
        "",
        f"IMD grid coverage: {summary['start_year']}–{summary['end_year']}.",
        "Classification metrics use May–November in held-out years. The classifier and rules "
        "are compared on the same days. The onset comparison includes independent IMD dates "
        "where a reference is available.",
        "",
    ]
    for region, result in summary["regions"].items():
        lines += [
            f"## {region}",
            "",
            f"Modes: {', '.join(result['modes_used'])}.",
            f"Test years: {', '.join(map(str, result['test_years'])) or 'none'}.",
            f"Classifier/rule agreement: {metric(result['classifier_rule_agreement'])}.",
            f"Independent onset pairs: {result['test_onset_matches_available']}/"
            f"{result['test_onset_reference_years']}. Mean absolute timing error in days: "
            f"{metric(result['test_onset_mae_days'])}.",
            "",
            f"Reference for daily phases: {result['source_for_phase_metrics']}.",
            "",
            "| Phase | Rules F1 | Forest F1 | Hybrid F1 | Support |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        if result["classifier"] is not None:
            for phase in PHASE_NAMES:
                f1 = [
                    metric(result[m]["per_phase"][phase]["f1"])
                    for m in ("rules", "classifier", "hybrid")
                ]
                count = result["classifier"]["per_phase"][phase]["support"]
                lines.append(f"| {phase} | {' | '.join(f1)} | {count} |")
        lines.append("")
    return "\n".join(lines) + "\n"


def cli(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m monsoon detect", description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=os.getenv("MONSOON_CONFIG", "configs/data.yaml")
    )
    parser.add_argument("--settings", type=Path, default=Path("configs/detection.yaml"))
    parser.add_argument("--references", type=Path, default=Path("data/reference/onset_dates.csv"))
    parser.add_argument("--atmosphere", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reports/detection"))
    parser.add_argument("--regions", nargs="+", help="State names, district IDs, 'all', or 'india'")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        run = run_detection(
            args.config, args.settings, args.references, args.atmosphere, args.output, args.regions
        )
    except (OSError, ValueError, SourceError, ValidationError) as exc:
        parser.exit(1, f"Detection failed: {exc}\n")
    print(f"Phase results: {run / 'phases.parquet'}")
    print(f"Evaluation: {run / 'metrics.md'}")
