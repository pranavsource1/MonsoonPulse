"""Run, inspect and schedule verified weather workflows."""

import argparse
import logging
from datetime import date
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from monsoon.agents.audit import AuditStore
from monsoon.agents.runtime import build_runtime
from monsoon.agents.schedule import refresh, scheduler
from monsoon.agents.settings import load_agent_settings
from monsoon.agents.state import Intent, WeatherRequest
from monsoon.agents.weather import WeatherUnavailable
from monsoon.config import load_config
from monsoon.rag.contracts import Persona


def cli(command: str, argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog=f"python -m monsoon {command}", description=__doc__)
    parser.add_argument("--settings", type=Path, default=Path("configs/agents.yaml"))
    if command in {"agent", "schedule"}:
        parser.add_argument(
            "--date", type=date.fromisoformat, help="Completed issue day (YYYY-MM-DD)"
        )
        parser.add_argument(
            "--live", action="store_true", help="Enable provisional Open-Meteo inputs"
        )
    if command == "agent":
        parser.add_argument("--region")
        parser.add_argument("--intent", choices=list(Intent))
        parser.add_argument("--persona", choices=list(Persona), default=Persona.FARMER)
        parser.add_argument("--query", default="")
    elif command == "schedule":
        parser.add_argument("--once", action="store_true")
    elif command == "audit":
        parser.add_argument("run_id")
    else:
        parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        settings = load_agent_settings(args.settings)
        if command == "audit":
            audit = AuditStore(settings.database, settings.audit_jsonl)
            record = audit.get(args.run_id)
            if record is None:
                raise ValueError("Unknown run ID")
            print(record.model_dump_json(indent=2))
            return
        if getattr(args, "live", False):
            settings.open_meteo.enabled = True
        runtime = build_runtime(settings)
        if command == "agent":
            request = WeatherRequest(
                region=args.region,
                issue_date=args.date,
                intent=args.intent,
                persona=args.persona,
                query=args.query,
            )
            print(runtime.run(request).model_dump_json(indent=2))
        elif command == "schedule":
            if args.date and not args.once:
                parser.error("--date applies to one-shot replays, not the daily schedule")
            states = load_config(settings.data_config, Path.cwd()).study.pilot_states
            if args.once:
                for result in refresh(runtime, states, args.date):
                    print(f"{result.region} {result.outcome} {result.run_id}")
            else:
                scheduler(runtime, states, settings).start()
        else:
            mermaid = runtime.graph.get_graph().draw_mermaid()
            if args.output:
                args.output.write_text(mermaid + "\n", encoding="utf-8")
            else:
                print(mermaid)
    except (OSError, ValueError, WeatherUnavailable, SQLAlchemyError) as exc:
        parser.exit(1, f"{command.capitalize()} failed: {exc}\n")
