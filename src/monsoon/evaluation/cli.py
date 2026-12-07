"""Build the report bundle from a frozen prediction run."""

import logging
from argparse import Namespace
from pathlib import Path

from huggingface_hub.errors import LocalEntryNotFoundError

from monsoon.agents.settings import load_agent_settings
from monsoon.evaluation.ablation import run_ablation
from monsoon.evaluation.baseline import SinglePrompt
from monsoon.evaluation.reporting import publish_research

LOG = logging.getLogger(__name__)


def publish(args: Namespace, data_run: Path, phase_run: Path, prediction_run: Path) -> None:
    comparison = None
    if not args.skip_ablation:
        baseline = None
        try:
            baseline = SinglePrompt(args.baseline_cache, download=args.download_baseline)
        except LocalEntryNotFoundError:
            LOG.warning("Single-prompt model cache is unavailable. Use --download-baseline.")
        settings = load_agent_settings(args.agents_config).model_copy(
            update={"data_config": args.config, "model_registry": args.registry}
        )
        comparison = run_ablation(
            settings,
            args.cases,
            args.ablation_output,
            baseline,
            args.manual_reviews,
            args.reviewer,
            data_run=data_run,
            phase_run=phase_run,
        )
        print(f"Ablation: {args.ablation_output / 'summary.md'}")
    publish_research(
        data_run,
        phase_run,
        prediction_run,
        args.research_output,
        comparison,
        args.ablation_output / "summary.md",
        Path("reports/benchmark/api_latency.json"),
    )
    print(f"Results and figures: {args.research_output / 'results.md'}")
