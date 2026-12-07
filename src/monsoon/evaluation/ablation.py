"""Compare archived runs with direct inference and a tool-free single prompt."""

import csv
import re
from collections.abc import Callable
from datetime import date
from os.path import relpath
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

import pandas as pd
import yaml
from pydantic import Field, HttpUrl

from monsoon.agents.routing import parse_query
from monsoon.agents.runtime import RegisteredPredictor, build_runtime
from monsoon.agents.settings import AgentSettings
from monsoon.agents.state import Intent, WeatherRequest
from monsoon.agents.verifier import DRY, NEGATION, SOWING, WET, check_break, short_forecasts
from monsoon.agents.weather import latest_artifact
from monsoon.config import ConfigModel
from monsoon.data.pipeline import write_json
from monsoon.detection.rules import Phase
from monsoon.evaluation.baseline import MODEL_ID, REVISION
from monsoon.prediction.config import HEAVY_MM
from monsoon.rag.advisory import advisory_facts
from monsoon.rag.contracts import Fact, ForecastEvidence, Persona, PhaseEvidence, ToolEvidence
from monsoon.rag.guards import NUMBER, numeric_claim_checks

FIELDS = (
    "issue_date",
    "valid_date",
    "lead",
    "point_mm",
    "low_mm",
    "median_mm",
    "high_mm",
    "heavy_probability",
)

FULL = "full_agentic_pipeline"
PREDICTOR = "standalone_predictor"
SINGLE = "single_prompt_llm"
VARIANTS = (FULL, PREDICTOR, SINGLE)
LINKS = re.compile(r"https?://[^\s)\]>]+", re.IGNORECASE)
PHASE_CLAIM = re.compile(
    r"\b(?:monsoon phase|phase of the monsoon)\s*(?:is|was|:)\s*(?:the\s+)?"
    r"(pre[- ]onset|onset|active|break|normal|withdrawal)\b",
    re.IGNORECASE,
)

RISK_AMOUNT = re.compile(
    rf"\bheavy[- ]rain(?:fall)? (?:risk|probability)\s*(?::|=|\bis\b)\s*{NUMBER}"
    rf"(?:\s*(?:[-–—]|\bto\b)\s*{NUMBER})?\s*(?:mm|cm|m)\b",
    re.IGNORECASE,
)


class Case(ConfigModel):
    id: str
    event: str
    event_date: date
    issue_date: date
    region: str
    persona: Persona
    source: HttpUrl
    question: str


class CaseList(ConfigModel):
    cases: list[Case] = Field(min_length=1)


class Measure(ConfigModel):
    case_id: str
    variant: str
    numeric_supported: int = 0
    numeric_claims: int = 0
    citations_supported: int = 0
    citations: int = 0
    consistent: bool | None = None
    actionability: int | None = Field(default=None, ge=1, le=5)
    latency_ms: float | None = None
    outcome: str
    output: dict[str, Any] | str | None = None


class ComparisonRow(ConfigModel):
    variant: str
    n: int
    numeric_faithfulness: float | None
    citation_validity: float | None
    internal_consistency: float | None
    actionability: float | None
    latency_ms: float | None
    numeric_claims: int
    citations: int
    consistency_cases: int
    actionability_cases: int


class Comparison(ConfigModel):
    registry_id: str
    baseline_model: str | None
    baseline_revision: str | None
    manual_reviewer: str | None
    cases: list[Case]
    rows: list[ComparisonRow]


def ratio(count: int, total: int) -> float | None:
    return count / total if total else None


def aggregate(
    registry: str, cases: list[Case], measures: list[Measure], baseline: bool, reviewer: str | None
) -> Comparison:
    rows = []
    for variant in VARIANTS:
        available = [
            row for row in measures if row.variant == variant and row.latency_ms is not None
        ]
        claims = sum(row.numeric_claims for row in available)
        citations = sum(row.citations for row in available)
        consistency = [row.consistent for row in available if row.consistent is not None]
        actionability = [row.actionability for row in available if row.actionability is not None]
        latencies = [row.latency_ms for row in available if row.latency_ms is not None]
        rows.append(
            ComparisonRow(
                variant=variant,
                n=len(available),
                numeric_claims=claims,
                citations=citations,
                numeric_faithfulness=ratio(sum(row.numeric_supported for row in available), claims),
                citation_validity=ratio(
                    sum(row.citations_supported for row in available), citations
                ),
                internal_consistency=ratio(sum(consistency), len(consistency)),
                actionability=ratio(sum(actionability), len(actionability)),
                latency_ms=median(latencies) if latencies else None,
                consistency_cases=len(consistency),
                actionability_cases=len(actionability),
            )
        )
    return Comparison(
        registry_id=registry,
        baseline_model=MODEL_ID if baseline else None,
        baseline_revision=REVISION if baseline else None,
        manual_reviewer=reviewer,
        cases=cases,
        rows=rows,
    )


def text_consistent(text: str, heavy: bool, dry: bool, reference_phase: Phase | None) -> bool:
    if RISK_AMOUNT.search(text):
        return False
    for clause in re.split(r"[.;!,]|\bbut\b", text.casefold()):
        action = SOWING.search(clause)
        if heavy and (
            DRY.search(clause) or (action and not NEGATION.search(clause[: action.start()]))
        ):
            return False
        if dry and WET.search(clause):
            return False
    claimed = [
        item.lower().replace("-", "_").replace(" ", "_") for item in PHASE_CLAIM.findall(text)
    ]
    return reference_phase is None or all(item == reference_phase.value for item in claimed)


def fact_numbers(facts: list[Fact]) -> list[Fact]:
    return [fact for fact in facts if isinstance(fact.value, float | int) or fact.unit == "date"]


def apply_manual_reviews(
    measures: list[Measure], reviews: Path | None, reviewer: str | None
) -> None:
    if reviews is None:
        if reviewer is not None:
            raise ValueError("Supply the manual reviews CSV for the reviewer ID")
        return
    if not reviewer or not reviewer.strip():
        raise ValueError("Record a reviewer name or ID with manual scores")
    by_case = {(row.case_id, row.variant): row for row in measures if row.latency_ms is not None}
    seen: set[tuple[str, str]] = set()
    with reviews.open(encoding="utf-8-sig", newline="") as file:
        for item in csv.DictReader(file):
            key = (item["case_id"], item["variant"])
            if not item["actionability"].strip():
                continue
            if key not in by_case or key in seen or not item["rationale"].strip():
                raise ValueError(f"Invalid or duplicate manual rating for {key}")
            score = int(item["actionability"])
            if not 1 <= score <= 5:
                raise ValueError(f"Actionability rating outside the rubric for {key}")
            by_case[key].actionability = score
            seen.add(key)


def run_ablation(
    settings: AgentSettings,
    cases_path: Path,
    output: Path,
    baseline: Callable[[str], str] | None,
    reviews: Path | None = None,
    reviewer: str | None = None,
    *,
    data_run: Path | None = None,
    phase_run: Path | None = None,
) -> Comparison:
    cases = CaseList.model_validate(yaml.safe_load(cases_path.read_text(encoding="utf-8"))).cases
    if len({case.id for case in cases}) != len(cases):
        raise ValueError("Ablation case IDs must be unique")
    predictor = RegisteredPredictor(settings)
    registry = str(predictor.engine.registry.meta["run_id"])
    data_run = data_run or latest_artifact(settings.data_artifacts, "manifest.json")
    runtime = build_runtime(
        settings, predictor=predictor, data_run=data_run, phase_run=phase_run, template_only=True
    )
    measures: list[Measure] = []
    findings: list[dict[str, Any]] = []

    for case in cases:
        request = WeatherRequest(
            region=case.region,
            issue_date=case.issue_date,
            intent=Intent.ADVISORY,
            query=case.question,
            persona=case.persona,
        )
        now = runtime.clock()
        plan = parse_query(request, runtime.districts, runtime.aliases, now, runtime.zone)
        # Warm the shared archive on the first case, before timing a variant.
        if not findings:
            runtime.source.archived(plan, now)

        start = perf_counter()
        result = runtime.run(request)
        full_ms = (perf_counter() - start) * 1000

        start = perf_counter()
        snapshot = runtime.source.archived(plan, now)
        values, _, _ = predictor(snapshot)
        raw_ms = (perf_counter() - start) * 1000

        reference = ToolEvidence(
            forecast=ForecastEvidence(tool_call_id="reference:prediction", values=values),
            phase=(
                PhaseEvidence(tool_call_id="reference:phase", value=snapshot.phase)
                if snapshot.phase
                else None
            ),
        )
        raw_evidence = reference.model_copy(update={"phase": None})
        facts, dates, _ = advisory_facts(reference, Persona.STUDENT_RESEARCHER)
        dates.append(snapshot.issue_date)
        full_facts, _, _ = advisory_facts(reference, case.persona)
        known = {
            (fact.name, fact.unit, fact.value, fact.valid_date, fact.district_id)
            for fact in full_facts
        }
        advisory = result.advisory
        has_output = bool(result.forecasts or result.phase or (advisory and advisory.facts))
        by_lead = {(row.district_id, row.lead): row for row in values}
        full_total = len(result.forecasts) * len(FIELDS)
        full_numbers = sum(
            saved is not None and getattr(row, field) == getattr(saved, field)
            for row in result.forecasts
            for saved in (by_lead.get((row.district_id, row.lead)),)
            for field in FIELDS
        )
        if advisory:
            numeric_advisory = fact_numbers(advisory.facts)
            full_total += len(numeric_advisory)
            full_numbers += sum(
                (fact.name, fact.unit, fact.value, fact.valid_date, fact.district_id) in known
                for fact in numeric_advisory
            )
            narratives = [
                advisory.headline,
                *(
                    part
                    for item in advisory.recommendations
                    for part in (item.text, item.rationale)
                ),
            ]
            claims = [
                ok for item in narratives for ok in numeric_claim_checks(item, full_facts, dates)
            ]
            full_total += len(claims)
            full_numbers += sum(claims)
        citation_count = (
            sum(len(item.citations) for item in advisory.recommendations) if advisory else 0
        )
        checks = result.assessment.checks
        cited = any(check.name == "grounded_citations" and check.passed for check in checks)
        measures.append(
            Measure(
                case_id=case.id,
                variant=FULL,
                latency_ms=full_ms,
                outcome=result.outcome,
                numeric_supported=full_numbers,
                numeric_claims=full_total,
                citations=citation_count,
                citations_supported=citation_count if cited else 0,
                consistent=(
                    not any(item.severity == "error" and not item.passed for item in checks)
                    if has_output
                    else None
                ),
                output=result.model_dump(mode="json", exclude={"advisory": {"evidence"}}),
            )
        )
        measures.append(
            Measure(
                case_id=case.id,
                variant=PREDICTOR,
                latency_ms=raw_ms,
                outcome="FORECAST",
                numeric_supported=len(FIELDS) * len(values),
                numeric_claims=len(FIELDS) * len(values),
                consistent=check_break(raw_evidence, runtime.settings).passed,
                output={"forecast": [row.model_dump(mode="json") for row in values]},
            )
        )

        if baseline is None:
            measures.append(Measure(case_id=case.id, variant=SINGLE, outcome="MODEL_UNAVAILABLE"))
        else:
            start = perf_counter()
            text = baseline(case.question)
            elapsed = (perf_counter() - start) * 1000
            claims = numeric_claim_checks(LINKS.sub(" ", text), facts, dates)
            short = short_forecasts(reference, runtime.settings)
            heavy = any(
                row.heavy_probability >= runtime.settings.heavy_probability for row in short
            )
            dry = bool(short) and all(row.high_mm <= runtime.settings.dry_high_mm for row in short)
            measures.append(
                Measure(
                    case_id=case.id,
                    variant=SINGLE,
                    latency_ms=elapsed,
                    outcome="RESPONSE" if text else "EMPTY_RESPONSE",
                    output=text,
                    numeric_supported=sum(claims),
                    numeric_claims=len(claims),
                    citations=len(LINKS.findall(text)),
                    consistent=(
                        text_consistent(
                            text, heavy, dry, snapshot.phase.phase if snapshot.phase else None
                        )
                        if text
                        else None
                    ),
                )
            )
        target = next((row for row in values if row.valid_date == case.event_date), None)
        findings.append(
            {
                "case_id": case.id,
                "event_date": case.event_date.isoformat(),
                "phase": snapshot.phase.phase.value if snapshot.phase else None,
                "phase_scope": snapshot.phase.region if snapshot.phase else None,
                "event_day_forecast": target.model_dump(mode="json") if target else None,
                "alert_threshold": runtime.settings.heavy_probability,
                "outcome": result.outcome,
                "run_id": result.run_id,
            }
        )

    # Read event-day observations only after each variant has produced its answer.
    observations = pd.read_parquet(
        data_run / "features.parquet",
        columns=["district_id", "date", "rain_observed_mm"],
        filters=[("district_id", "in", sorted({case.region for case in cases}))],
    ).set_index(["district_id", "date"])["rain_observed_mm"]
    for case, finding in zip(cases, findings, strict=True):
        observed = observations.get((case.region, pd.Timestamp(case.event_date)))
        finding["event_day_observed_mm"] = float(observed) if pd.notna(observed) else None
        finding["heavy_threshold_mm"] = HEAVY_MM

    apply_manual_reviews(measures, reviews, reviewer)
    reviewed_by = reviewer if any(row.actionability is not None for row in measures) else None
    summary = aggregate(registry, cases, measures, baseline is not None, reviewed_by)
    publish(output, summary, measures, findings)
    return summary


def display(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def publish(
    output: Path, report: Comparison, measures: list[Measure], findings: list[dict[str, Any]]
) -> None:
    output.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Historical event ablation",
        "",
        f"Forecast registry {report.registry_id}. Timings exclude model startup.",
        "The full pipeline uses verified template rendering and the registered knowledge base.",
        "",
        "| Variant | Responses | Numeric fidelity | Citations | Consistency | "
        "Manual actionability | Median ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report.rows:
        proportions = [
            "—" if score is None else f"{score:.1%} ({n})"
            for score, n in (
                (row.numeric_faithfulness, row.numeric_claims),
                (row.citation_validity, row.citations),
                (row.internal_consistency, row.consistency_cases),
            )
        ]
        values = [
            row.variant.replace("_", " "),
            str(row.n),
            *proportions,
            display(row.actionability),
            display(row.latency_ms, 1),
        ]
        lines.append("| " + " | ".join(values) + " |")
    lines += [
        "",
        "Parentheses give the denominators. An em dash represents an unavailable score.",
        "Single-prompt text is experimental model output. Use the event notes and verified sources "
        "for evidence.",
        "",
        "## Event notes",
        "",
    ]
    for case, finding in zip(report.cases, findings, strict=True):
        phase = finding["phase"] or "unavailable"
        target = finding["event_day_forecast"]
        note = f"The detector returned {phase} on the issue day."
        if target:
            note += (
                f" The archived lead-{target['lead']} median was {target['median_mm']:.1f} mm "
                f"with heavy-rain probability {target['heavy_probability']:.1%} "
                f"against an alert threshold of {finding['alert_threshold']:.1%}."
            )
            observed = finding["event_day_observed_mm"]
            if observed is not None:
                note += (
                    f" District-average gridded rainfall was {observed:.1f} mm on the target date."
                )
                if observed >= finding["heavy_threshold_mm"] and (
                    target["heavy_probability"] < finding["alert_threshold"]
                ):
                    note += " The model missed the heavy-rain alert at this lead."
            note += " IMD's episode report describes local rainfall during a different window."
        lines.append(
            f"- **{case.id}** · Issue {case.issue_date}, event {case.event_date}. "
            f"{note} [IMD report]({case.source})"
        )
    rubric = Path(relpath(Path("docs/evaluation.md").resolve(), output.resolve())).as_posix()
    lines += ["", f"See the [rubric and protocol]({rubric}) for interpretation.", ""]
    with TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        write_json(stage / "summary.json", report.model_dump(mode="json"))
        write_json(
            stage / "details.json",
            {
                "registry_id": report.registry_id,
                "findings": findings,
                "measures": [row.model_dump(mode="json") for row in measures],
            },
        )
        (stage / "summary.md").write_text("\n".join(lines), encoding="utf-8")
        with (stage / "manual_scores.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["case_id", "variant", "actionability", "rationale"])
            writer.writerows(
                (row.case_id, row.variant, "", "") for row in measures if row.latency_ms is not None
            )
        if not (output / "manual_scores.csv").is_file():
            (stage / "manual_scores.csv").replace(output / "manual_scores.csv")
        for name in ("details.json", "summary.md", "summary.json"):
            (stage / name).replace(output / name)
