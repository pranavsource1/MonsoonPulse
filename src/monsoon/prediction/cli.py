"""CLI for training, offline scoring and historical forecast previews."""

import argparse
import json
import logging
import os
from pathlib import Path

import pandas as pd
from pydantic import ValidationError

from monsoon.config import load_config
from monsoon.data.sources import SourceError
from monsoon.prediction.data import load_features, read_manifest
from monsoon.prediction.pipeline import evaluation_artifacts, train
from monsoon.prediction.runtime import PredictionEngine


def _latest(root: Path, manifest: str) -> Path:
    choices = sorted(root.glob(f"*/{manifest}"))
    if not choices:
        raise ValueError(f"No completed artifacts under {root}. Run the earlier phase first.")
    return choices[-1].parent


def cli(command: str, argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog=f"python -m monsoon {command}", description=__doc__)
    parser.add_argument("--data-run", type=Path)
    parser.add_argument(
        "--config", type=Path, default=os.getenv("MONSOON_CONFIG", "configs/data.yaml")
    )
    parser.add_argument("--phase-run", type=Path)
    parser.add_argument("--registry", type=Path, default=Path("models/registry.json"))
    if command == "train":
        parser.add_argument("--settings", type=Path, default=Path("configs/models.yaml"))
        parser.add_argument("--states", nargs="+")
    if command == "evaluate":
        parser.add_argument("--output", type=Path, default=Path("reports/prediction"))
        parser.add_argument("--research-output", type=Path, default=Path("reports/evaluation"))
        parser.add_argument("--ablation-output", type=Path, default=Path("reports/ablation"))
        parser.add_argument("--cases", type=Path, default=Path("configs/evaluation_cases.yaml"))
        parser.add_argument("--agents-config", type=Path, default=Path("configs/agents.yaml"))
        parser.add_argument("--baseline-cache", type=Path, default=Path("data/raw/ablation-model"))
        parser.add_argument("--download-baseline", action="store_true")
        parser.add_argument("--skip-ablation", action="store_true")
        parser.add_argument("--manual-reviews", type=Path)
        parser.add_argument("--reviewer")
    if command == "forecast":
        parser.add_argument("--district", required=True, help="Canonical district ID")
        parser.add_argument("--as-of", required=True, help="Historical issue date, YYYY-MM-DD")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = load_config(args.config, Path.cwd())
        data_run = args.data_run or _latest(config.paths.processed, "manifest.json")
        phase_root = Path("reports/detection")
        phase_run = args.phase_run
        if phase_run is None and command == "train" and not any(phase_root.glob("*/metrics.json")):
            from monsoon.detection.pipeline import run_detection

            phase_run = run_detection(
                args.config,
                Path("configs/detection.yaml"),
                Path("data/reference/onset_dates.csv"),
                None,
                phase_root,
                args.states,
            )
            print(f"Phase results: {phase_run}")
        phase_run = phase_run or _latest(phase_root, "metrics.json")
        if command == "train":
            states = args.states or config.study.pilot_states
            output = train(data_run, phase_run, args.settings, states, args.registry)
            print(f"Validation-selected registry: {output}")
        elif command == "evaluate":
            from monsoon.evaluation.cli import publish

            output = evaluation_artifacts(args.registry, data_run, phase_run, args.output)
            print(f"Held-out evaluation: {output / 'metrics.md'}")
            publish(args, data_run, phase_run, output)
        else:
            registry = read_manifest(args.registry.parent, args.registry.name)
            cutoff = pd.Timestamp(args.as_of)
            # An explicit historical date is required. Read the test partition only if requested.
            frame = load_features(
                data_run,
                phase_run,
                registry["states"],
                include_test=cutoff.year > registry["validation"][1],
            )
            history = frame.loc[frame["district_id"].eq(args.district) & frame["date"].le(cutoff)]
            if history.empty or not history["date"].eq(cutoff).any():
                raise ValueError("The requested district/date is absent from the historical data")
            forecast = PredictionEngine(args.registry).forecast(history)
            print(json.dumps([day.model_dump(mode="json") for day in forecast], indent=2))
    except (OSError, RuntimeError, SourceError, ValueError, ValidationError) as exc:
        parser.exit(1, f"{command.capitalize()} failed: {exc}\n")
