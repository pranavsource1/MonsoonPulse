"""Build the knowledge index and inspect guarded advisories from local evidence."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from monsoon.agents.settings import load_verifier_settings
from monsoon.agents.verifier import assess
from monsoon.llm.providers import ProviderError, from_environment
from monsoon.rag.advisory import compose
from monsoon.rag.contracts import AdvisoryRequest, Persona, ToolEvidence
from monsoon.rag.retrieve import LocalEncoder, RetrievalError, build_index, open_guidance_store
from monsoon.rag.settings import load_rag_settings


def cli(command: str, argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog=f"python -m monsoon {command}", description=__doc__)
    parser.add_argument("--settings", type=Path, default=Path("configs/rag.yaml"))
    if command == "kb":
        parser.add_argument("action", choices=["download-model", "build"])
    else:
        parser.add_argument("--persona", choices=list(Persona), required=True)
        parser.add_argument("--region", required=True, help="Use a canonical state or district ID")
        parser.add_argument("--query", default="")
        parser.add_argument("--evidence", help="Tool evidence JSON file or '-' for standard input")
    args = parser.parse_args(argv)
    try:
        settings = load_rag_settings(args.settings)
        if command == "kb":
            if args.action == "download-model":
                encoder = LocalEncoder(settings, download=True)
                encoder.encode(["Weather guidance retrieval"])
                print(f"Embedding model available: {encoder.identity}")
            else:
                count = build_index(settings, LocalEncoder(settings))
                print(f"Indexed {count} verified source chunks: {settings.index}")
            return
        request = AdvisoryRequest(persona=args.persona, region=args.region, query=args.query)
        evidence = ToolEvidence()
        if args.evidence:
            text = (
                sys.stdin.read()
                if args.evidence == "-"
                else Path(args.evidence).read_text(encoding="utf-8-sig")
            )
            evidence = ToolEvidence.model_validate_json(text)
        caveats = []
        try:
            store = open_guidance_store(settings, LocalEncoder(settings))
        except (OSError, ValueError, RetrievalError):
            store = None
            caveats.append("Knowledge-base index unavailable. Build it from registered sources.")
        try:
            provider = from_environment()
        except ProviderError:
            provider = None
            caveats.append("Language model configuration unavailable. Used the template.")
        result = compose(request, evidence, store, settings, provider, setup_caveats=tuple(caveats))
        if result.advisory.recommendations:
            controls = load_verifier_settings(Path("configs/verifier.yaml"))
            checks = assess(evidence, request, result, [], datetime.now(UTC), controls)
            if any(item.severity == "error" for item in checks.checks):
                result.advisory = result.advisory.model_copy(
                    update={
                        "headline": "Forecast confidence is low. Check the latest IMD bulletin.",
                        "recommendations": [],
                        "citations": [],
                        "facts": [],
                        "ranked_districts": [],
                        "valid_dates": [],
                        "evidence": None,
                        "guidance_status": "insufficient_guidance",
                    }
                )
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=True))
    except (OSError, ValueError, ValidationError, RetrievalError) as exc:
        parser.exit(1, f"{command.capitalize()} failed: {exc}\n")
