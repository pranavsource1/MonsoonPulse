"""Command-line entry point for weather preprocessing."""

import argparse
import logging
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from monsoon.config import load_config
from monsoon.data.pipeline import run_data
from monsoon.data.sources import SourceError


def main() -> None:
    if sys.argv[1:2] == ["serve"]:
        from monsoon.api.cli import cli as serve_cli

        serve_cli(sys.argv[2:])
        return
    if sys.argv[1:2] and sys.argv[1] in {"agent", "audit", "schedule", "graph"}:
        from monsoon.agents.cli import cli as agents_cli

        agents_cli(sys.argv[1], sys.argv[2:])
        return
    if sys.argv[1:2] and sys.argv[1] in {"kb", "advisory"}:
        from monsoon.rag.cli import cli as advisory_cli

        advisory_cli(sys.argv[1], sys.argv[2:])
        return
    if sys.argv[1:2] and sys.argv[1] in {"train", "evaluate", "forecast"}:
        from monsoon.prediction.cli import cli as prediction_cli

        prediction_cli(sys.argv[1], sys.argv[2:])
        return
    if sys.argv[1:2] == ["detect"]:
        from monsoon.detection.pipeline import cli

        cli(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(
        description="Prepare historical IMD data by district",
        epilog=(
            "Other commands: detect, train, evaluate, forecast, kb, advisory, agent, audit, "
            "schedule, graph, serve. Run a command with --help."
        ),
    )
    parser.add_argument(
        "command",
        choices=["data", "features"],
        help="Build all data products. 'features' recomputes them from cached inputs.",
    )
    parser.add_argument(
        "--config", type=Path, default=os.getenv("MONSOON_CONFIG", "configs/data.yaml")
    )
    parser.add_argument("--states", nargs="+", help="Names of states or 'all'")
    parser.add_argument("--start-year", type=int)
    parser.add_argument("--end-year", type=int)
    parser.add_argument("--train-end-year", type=int)
    parser.add_argument("--validation-end-year", type=int)
    parser.add_argument(
        "--download", action="store_true", help="Fetch missing annual files via imdlib"
    )
    parser.add_argument("--rain-only", action="store_true", help="Skip optional temperature data")
    args = parser.parse_args()
    if args.command == "features" and args.download:
        parser.error("'features' runs offline. Use 'data --download' to fetch missing files.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = load_config(args.config, Path.cwd())
        overrides = {
            name: getattr(args, name)
            for name in ("start_year", "end_year", "train_end_year", "validation_end_year")
            if getattr(args, name) is not None
        }
        config.study = type(config.study).model_validate({**config.study.model_dump(), **overrides})
        if args.rain_only:
            config.imd.include_temperature = False
        manifest = run_data(
            config, args.config, args.states or config.study.pilot_states, download=args.download
        )
    except (OSError, SourceError, ValidationError, ValueError) as exc:
        parser.exit(1, f"Data preparation failed: {exc}\n")
    run_id = manifest["run_id"]
    print(
        f"Prepared {manifest['observations']} district-days "
        f"across {manifest['district_count']} districts"
    )
    print(f"Artifacts: {config.paths.processed / run_id}")
    print(f"Quality report: {config.paths.reports / run_id / 'quality.md'}")


if __name__ == "__main__":
    main()
