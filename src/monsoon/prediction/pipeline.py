"""Tune on training folds, freeze a validation selection, and evaluate held-out years."""

import logging
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import joblib
import numpy as np
import pandas as pd
import torch

from monsoon.data.pipeline import sha256, write_json
from monsoon.prediction.baselines import Persistence, Prediction, Preprocessor
from monsoon.prediction.config import (
    CANDIDATES,
    HEAVY_MM,
    IMD_THRESHOLDS_SOURCE,
    ForecastSettings,
    LSTMSettings,
    RFSettings,
    XGBSettings,
    load_settings,
)
from monsoon.prediction.data import Samples, build_samples, load_features, read_manifest
from monsoon.prediction.learners import Boosting, Forest, Learner
from monsoon.prediction.lstm import RainfallLSTM, Recurrent
from monsoon.prediction.metrics import choose, compare, scoreable

LOG = logging.getLogger(__name__)
Tunable = RFSettings | XGBSettings | LSTMSettings


def fit_model(
    settings: ForecastSettings,
    config: Tunable,
    samples: Samples,
    *,
    events: bool,
) -> Learner:
    if isinstance(config, RFSettings):
        return Forest.fit(samples, config, settings.seed, settings.threads)
    if isinstance(config, XGBSettings):
        return Boosting.fit(samples, config, settings.seed, settings.threads, events=events)
    return Recurrent.fit(samples, config, settings.seed, settings.threads)


def subset(
    frame: pd.DataFrame,
    matrix: np.ndarray,
    first: int,
    last: int,
    settings: ForecastSettings,
    *,
    complete: bool,
) -> Samples:
    result = build_samples(
        frame,
        matrix,
        first,
        last,
        settings.issue_months,
        settings.sequence_days,
        complete_targets=complete,
    )
    if not len(result.rows):
        raise ValueError(f"No eligible forecast samples for {first}–{last}")
    return result


def tune(
    frame: pd.DataFrame,
    first: int,
    train_end: int,
    settings: ForecastSettings,
) -> tuple[dict[str, Tunable], dict[str, list[dict[str, Any]]]]:
    if any(not first < year <= train_end for year in settings.cv_years):
        raise ValueError("All CV assessment years must follow the first year and lie in training")
    candidates: dict[str, list[Tunable]] = {
        "rf": list(settings.rf),
        "xgb": list(settings.xgb),
        "lstm": list(settings.lstm),
    }
    report: dict[str, list[dict[str, Any]]] = {
        name: [{"params": cfg.model_dump(), "fold_mae": {}} for cfg in configs]
        for name, configs in candidates.items()
    }
    for year in settings.cv_years:
        before = frame.loc[frame["date"].dt.year.lt(year)]
        through = frame.loc[frame["date"].dt.year.le(year)].reset_index(drop=True)
        pre = Preprocessor.fit(before)
        matrix = pre.transform(through)
        train = subset(through, matrix, first, year - 1, settings, complete=True)
        assess = subset(through, matrix, year, year, settings, complete=False)
        mask = scoreable(assess.valid, assess.actual, settings.score_months)
        if not mask.any():
            raise ValueError(f"No scored targets in CV year {year}")
        for name, configs in candidates.items():
            for i, cfg in enumerate(configs):
                LOG.info(
                    "CV %s, %s candidate %s (%s training examples)",
                    year,
                    name,
                    i + 1,
                    len(train.rows),
                )
                point = fit_model(settings, cfg, train, events=False).predict(assess).point
                mae = float(np.abs(point[mask] - assess.actual[mask]).mean())
                if not np.isfinite(mae):
                    raise ValueError(f"{name} produced a non-finite CV score")
                report[name][i]["fold_mae"][str(year)] = mae
                LOG.info("CV %s, %s candidate %s MAE %.3f mm", year, name, i + 1, mae)
    best = {}
    for name, rows in report.items():
        for row in rows:
            row["mean_mae"] = float(np.mean(list(row["fold_mae"].values())))
        best[name] = candidates[name][int(np.argmin([row["mean_mae"] for row in rows]))]
    return best, report


def predict_all(
    models: dict[str, Learner], pre: Preprocessor, persistence: Persistence, samples: Samples
) -> dict[str, Prediction]:
    return {
        "climatology": pre.climate.predict(samples),
        "persistence": persistence.predict(samples),
        **{name: model.predict(samples) for name, model in models.items()},
    }


def _save_models(
    folder: Path,
    models: dict[str, Learner],
    pre: Preprocessor,
    persistence: Persistence,
) -> None:
    recurrent = models["lstm"]
    if not isinstance(recurrent, Recurrent):
        raise TypeError("Expected a fitted PyTorch model")
    torch.save(recurrent.network.state_dict(), folder / "lstm_state.pt")
    joblib.dump(
        {"preprocessor": pre, "persistence": persistence, "rf": models["rf"], "xgb": models["xgb"]},
        folder / "estimators.joblib",
        compress=3,
    )


def _fingerprints(data_run: Path, phase_run: Path) -> dict[str, str]:
    return {
        "data_id": read_manifest(data_run, "manifest.json")["data_sha256"],
        "data_manifest": sha256(data_run / "manifest.json"),
        "phase_manifest": sha256(phase_run / "metrics.json"),
        "phase_oof": sha256(phase_run / "phase_oof.parquet"),
    }


def train(
    data_run: Path,
    phase_run: Path,
    settings_path: Path,
    states: list[str],
    registry_path: Path,
) -> Path:
    settings = load_settings(settings_path)
    data = read_manifest(data_run, "manifest.json")
    first = data["years"][0]
    train_end, validation_end = data["train_end_year"], data["validation_end_year"]
    frame = load_features(data_run, phase_run, states)
    best, search = tune(frame, first, train_end, settings)
    pre = Preprocessor.fit(frame.loc[frame["date"].dt.year.le(train_end)])
    matrix = pre.transform(frame)
    training = subset(frame, matrix, first, train_end, settings, complete=True)
    validation = subset(frame, matrix, train_end + 1, validation_end, settings, complete=False)
    models: dict[str, Learner] = {}
    for name, cfg in best.items():
        LOG.info("Final training %s on %s examples", name, len(training.rows))
        models[name] = fit_model(settings, cfg, training, events=True)
    persistence = Persistence.fit(training)
    valid_metrics = compare(
        validation,
        predict_all(models, pre, persistence, validation),
        settings.score_months,
        settings.alert_probability,
    )
    selected = choose(valid_metrics)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    runs = registry_path.parent / "runs"
    runs.mkdir(exist_ok=True)
    payload = {
        "run_id": run_id,
        "artifact_dir": f"runs/{run_id}",
        "training": [first, train_end],
        "validation": [train_end + 1, validation_end],
        "states": sorted(frame["state"].unique()),
        "input_hashes": _fingerprints(data_run, phase_run),
        "feature_count": matrix.shape[1],
        "seed": settings.seed,
        "settings": settings.model_dump(mode="json"),
        "hyperparameters": {name: cfg.model_dump(mode="json") for name, cfg in best.items()},
        "training_cv": search,
        "validation_metrics": valid_metrics,
        "selected_by_region_and_lead": selected,
        "heavy_threshold_mm": HEAVY_MM,
        "imd_threshold_source": IMD_THRESHOLDS_SOURCE,
    }
    with TemporaryDirectory(dir=registry_path.parent, prefix=".train-") as tmp:
        staging = Path(tmp) / run_id
        staging.mkdir()
        _save_models(staging, models, pre, persistence)
        write_json(staging / "registry.json", payload)
        snapshot = Path(tmp) / "registry.json"
        write_json(snapshot, payload)
        staging.rename(runs / run_id)
        snapshot.replace(registry_path)
    return registry_path


class ModelRegistry:
    """Load artifacts from a trusted local training run."""

    def __init__(self, path: Path) -> None:
        self.meta = read_manifest(path.parent, path.name)
        self.settings = ForecastSettings.model_validate(self.meta["settings"])
        folder = path.parent / self.meta["artifact_dir"]
        bundle = joblib.load(folder / "estimators.joblib")
        self.pre: Preprocessor = bundle["preprocessor"]
        self.persistence: Persistence = bundle["persistence"]
        config = LSTMSettings.model_validate(self.meta["hyperparameters"]["lstm"])
        torch.set_num_threads(self.settings.threads)
        network = RainfallLSTM(self.meta["feature_count"], config.hidden)
        network.load_state_dict(
            torch.load(folder / "lstm_state.pt", weights_only=True, map_location="cpu")
        )
        network.eval()
        self.models: dict[str, Learner] = {
            "rf": bundle["rf"],
            "xgb": bundle["xgb"],
            "lstm": Recurrent(network, config.batch_size),
        }

    def candidates(self, samples: Samples) -> dict[str, Prediction]:
        return predict_all(self.models, self.pre, self.persistence, samples)


def _markdown(report: dict[str, Any]) -> str:
    def fmt(value: float | None) -> str:
        return "—" if value is None else f"{value:.3f}"

    lines = [
        "# Held-out rainfall evaluation",
        "",
        f"Test years {report['test_years'][0]}–{report['test_years'][1]}.",
        "Models were selected by validation MAE before test evaluation. "
        "The climatology point forecast is the training mean; learned models use the median.",
        "",
        "## Choices frozen from validation",
        "",
        "| State | Lead | Selection | Test MAE (mm) | Skill vs climatology | "
        "Skill vs persistence | 80% interval coverage | Heavy POD |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["selected_test_metrics"]:
        lines.append(
            f"| {row['region']} | {row['lead']} | {row['model']} | {fmt(row['mae'])} | "
            f"{fmt(row['skill_vs_climatology'])} | {fmt(row['skill_vs_persistence'])} | "
            f"{fmt(row['coverage_80'])} | {fmt(row['heavy_pod'])} |"
        )
    lines.extend(
        [
            "",
            "## All candidates",
            "",
            "| State | Lead | Model | MAE | RMSE | R² | Skill vs climatology | "
            "Skill vs persistence | Coverage | Heavy events | POD | FAR | CSI | Brier |",
            "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | "
            "---: | ---: | ---: | ---: | ---: |",
        ]
    )
    fields = ["mae", "rmse", "r2", "skill_vs_climatology", "skill_vs_persistence", "coverage_80"]
    event_fields = ["heavy_pod", "heavy_far", "heavy_csi", "heavy_brier"]
    for row in report["test_metrics"]:
        values = [
            *(fmt(row[k]) for k in fields),
            str(row["heavy_events"]),
            *(fmt(row[k]) for k in event_fields),
        ]
        lines.append(f"| {row['region']} | {row['lead']} | {row['model']} | {' | '.join(values)} |")
    return "\n".join(lines) + "\n"


def evaluation_artifacts(
    registry_path: Path, data_run: Path, phase_run: Path, output: Path
) -> Path:
    """Reuse the frozen score for this registry, or score a new registry once."""
    meta = read_manifest(registry_path.parent, registry_path.name)
    if _fingerprints(data_run, phase_run) != meta["input_hashes"]:
        raise ValueError("Evaluation inputs differ from the inputs recorded at training")
    destination = output / meta["run_id"]
    if (destination / "metrics.json").is_file():
        report = read_manifest(destination, "metrics.json")
        if report["run_id"] != meta["run_id"]:
            raise ValueError(f"Unexpected registry ID in {destination}")
        return destination
    return evaluate(registry_path, data_run, phase_run, output)


def evaluate(registry_path: Path, data_run: Path, phase_run: Path, output: Path) -> Path:
    registry = ModelRegistry(registry_path)
    if _fingerprints(data_run, phase_run) != registry.meta["input_hashes"]:
        raise ValueError("Evaluation inputs differ from the inputs recorded at training")
    destination = output / registry.meta["run_id"]
    if destination.exists():
        raise ValueError(f"Test evaluation already exists: {destination}")
    frame = load_features(data_run, phase_run, registry.meta["states"], include_test=True)
    last = read_manifest(data_run, "manifest.json")["years"][1]
    first = registry.meta["validation"][1] + 1
    samples = subset(
        frame, registry.pre.transform(frame), first, last, registry.settings, complete=False
    )
    all_predictions = registry.candidates(samples)
    records = compare(
        samples,
        all_predictions,
        registry.settings.score_months,
        registry.settings.alert_probability,
    )
    selection = registry.meta["selected_by_region_and_lead"]
    best = [
        record
        for record in records
        if selection[record["region"]][str(record["lead"])]["model"] == record["model"]
    ]
    report = {
        "run_id": registry.meta["run_id"],
        "test_years": [first, last],
        "score_months": registry.settings.score_months,
        "alert_probability": registry.settings.alert_probability,
        "candidates": list(CANDIDATES),
        "selected_test_metrics": best,
        "test_metrics": records,
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix=".evaluation-") as tmp:
        stage = Path(tmp) / destination.name
        stage.mkdir()
        write_json(stage / "metrics.json", report)
        pd.DataFrame(records).drop(columns=["mae_by_year"]).to_csv(
            stage / "metrics.csv", index=False
        )
        (stage / "metrics.md").write_text(_markdown(report), encoding="utf-8")
        stage.rename(destination)
    return destination
