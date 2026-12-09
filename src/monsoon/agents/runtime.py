"""Connect the real weather and model artifacts to the typed graph."""

from functools import cached_property
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

from monsoon.agents.audit import AuditStore
from monsoon.agents.graph import WeatherGraph
from monsoon.agents.settings import AgentSettings, load_verifier_settings
from monsoon.agents.state import AgentState, DistrictInfo, ModelQuality, Snapshot
from monsoon.agents.weather import ArchiveWeather, latest_artifact
from monsoon.llm.providers import ProviderError, from_environment
from monsoon.prediction.data import region_key
from monsoon.prediction.runtime import ForecastDay, PredictionEngine
from monsoon.rag.advisory import compose
from monsoon.rag.contracts import AdvisoryRequest, AdvisoryResult
from monsoon.rag.retrieve import LocalEncoder, RetrievalError, open_guidance_store
from monsoon.rag.settings import load_rag_settings


class RegisteredPredictor:
    def __init__(self, settings: AgentSettings) -> None:
        self.settings = settings

    @cached_property
    def engine(self) -> PredictionEngine:
        return PredictionEngine(self.settings.model_registry)

    def __call__(self, snapshot: Snapshot) -> tuple[list[ForecastDay], list[ModelQuality], str]:
        frame = pd.DataFrame([row.as_mapping() for row in snapshot.rows])
        frame["date"] = pd.to_datetime(frame["date"])
        values = []
        for _, history in frame.groupby("district_id", sort=True):
            values.extend(self.engine.forecast(history))
        registry = self.engine.registry.meta
        months = registry["settings"]["score_months"]
        keys = {
            (value.district_id.split("/")[0], value.lead, value.model)
            for value in values
            if value.valid_date.month in months
        }
        quality = []
        for row in registry["validation_metrics"]:
            if (row["region"], row["lead"], row["model"]) not in keys:
                continue
            skills = [
                row[field]
                for field in ("skill_vs_climatology", "skill_vs_persistence")
                if row.get(field) is not None
            ]
            quality.append(
                ModelQuality(
                    region=row["region"],
                    lead=row["lead"],
                    model=row["model"],
                    skill=min(skills) if skills else None,
                    coverage=row["coverage_80"],
                )
            )
        return values, quality, str(registry["run_id"])


class GroundedDecision:
    def __init__(self, settings: AgentSettings, *, template_only: bool = False) -> None:
        self.template_only = template_only
        self.settings = load_rag_settings(settings.rag_config)
        self.encoder = LocalEncoder(self.settings)

    def warmup(self) -> None:
        """Load the local embedding model before the API signals readiness."""
        try:
            store = open_guidance_store(self.settings, self.encoder)
            if store.index is not None:
                self.encoder.encode(["Rainfall guidance"])
        except (OSError, ValueError, RetrievalError):
            # The normal request path can still search the registered text offline.
            return

    def __call__(
        self,
        request: AdvisoryRequest,
        state: AgentState,
        deterministic: bool,
    ) -> AdvisoryResult:
        notes = []
        try:
            store = open_guidance_store(self.settings, self.encoder)
        except (OSError, ValueError, RetrievalError):
            store = None
            notes.append("Knowledge index unavailable. Rebuild it from the source register.")
        provider = None
        if not (deterministic or self.template_only):
            try:
                provider = from_environment()
            except ProviderError:
                notes.append("Language model configuration unavailable. Used the template.")
        return compose(
            request, state.evidence, store, self.settings, provider, setup_caveats=tuple(notes)
        )


def _aliases(archive: ArchiveWeather, districts: list[DistrictInfo]) -> dict[str, str]:
    catalog = yaml.safe_load(archive.data.paths.district_names.read_text(encoding="utf-8"))
    known = {item.id for item in districts}
    states = {region_key(item.state) for item in districts}
    choices = {
        name: region_key(target)
        for name, target in catalog.get("states", {}).items()
        if region_key(target) in states
    }
    occurrences: dict[str, set[str]] = {}
    for state, mappings in catalog.get("districts", {}).items():
        for alias, name in mappings.items():
            target = f"{region_key(state)}/{region_key(name)}"
            if target in known:
                choices[f"{state}/{alias}"] = target
                occurrences.setdefault(alias, set()).add(target)
    choices.update(
        {name: next(iter(targets)) for name, targets in occurrences.items() if len(targets) == 1}
    )
    return choices


def build_runtime(
    settings: AgentSettings,
    *,
    predictor: RegisteredPredictor | None = None,
    data_run: Path | None = None,
    phase_run: Path | None = None,
    template_only: bool = False,
    warm_guidance: bool = False,
) -> WeatherGraph:
    archive = ArchiveWeather(
        settings,
        data_run or latest_artifact(settings.data_artifacts, "manifest.json"),
        phase_run or latest_artifact(settings.phase_artifacts, "metrics.json"),
    )
    districts = archive.districts
    decision = GroundedDecision(settings, template_only=template_only)
    if warm_guidance:
        decision.warmup()
    return WeatherGraph(
        districts,
        _aliases(archive, districts),
        archive,
        predictor or RegisteredPredictor(settings),
        decision,
        AuditStore(settings.database, settings.audit_jsonl),
        load_verifier_settings(settings.verifier_config),
        ZoneInfo(settings.timezone),
    )
