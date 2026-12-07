"""Causal daily phase rules and the hybrid decision policy."""

from dataclasses import dataclass
from datetime import date as Date
from enum import StrEnum

from pydantic import BaseModel, Field

from monsoon.detection.config import DetectionSettings, ForestSettings


class Phase(StrEnum):
    PRE_ONSET = "pre_onset"
    ONSET = "onset"
    ACTIVE = "active"
    BREAK = "break"
    NORMAL = "normal"
    WITHDRAWAL = "withdrawal"


class Mode(StrEnum):
    RAINFALL_ONLY = "RAINFALL_ONLY"
    FULL_CRITERIA = "FULL_CRITERIA"


@dataclass(frozen=True)
class Atmosphere:
    wind_top_hpa: float | None = None
    u850_knots: float | None = None
    olr_w_m2: float | None = None

    @property
    def complete(self) -> bool:
        return None not in (self.wind_top_hpa, self.u850_knots, self.olr_w_m2)


@dataclass(frozen=True)
class Evidence:
    date: Date
    rain_mm: float | None
    wet_pair_fraction: float | None
    rain_coverage: float
    pair_coverage: float
    rainfall_z: float | None
    atmosphere: Atmosphere | None = None


class Criterion(BaseModel):
    name: str
    threshold: str
    observed: float | int | str | None
    met: bool | None


class PhaseResult(BaseModel):
    region: str
    date: Date
    phase: Phase
    rule_phase: Phase
    mode: Mode
    confidence: float = Field(ge=0, le=1)
    criteria: list[Criterion]
    caveats: list[str]
    onset_date: Date | None
    days_since_onset: int | None
    transition: Phase | None = None
    tie_candidate: Phase | None = None
    watch_phase: Phase | None = None
    classifier_phase: Phase | None = None
    classifier_probability: float | None = None
    disagreement: bool | None = None
    decision: str = "rule"


class RuleEngine:
    def __init__(self, region: str, settings: DetectionSettings) -> None:
        self.region = region
        self.settings = settings
        self.previous: Date | None = None
        self.onset: Date | None = None
        self.withdrawn = False
        self.active_days = 0
        self.break_days = 0
        self.dry_days = 0

    def update(self, evidence: Evidence) -> PhaseResult:
        day = evidence.date
        if self.previous is not None and day <= self.previous:
            raise ValueError("Rule evidence must be supplied in increasing date order")
        new_year = self.previous is None or day.year != self.previous.year
        consecutive = not new_year and self.previous is not None and (day - self.previous).days == 1
        if new_year:
            self.onset = None
            self.withdrawn = False
        if not consecutive:
            self.active_days = self.break_days = self.dry_days = 0
        self.previous = day
        return self._assess(evidence, consecutive)

    def _assess(self, obs: Evidence, consecutive: bool) -> PhaseResult:
        cfg = self.settings
        mmdd = obs.date.strftime("%m-%d")
        onset_window = cfg.onset_first <= mmdd <= cfg.onset_last
        pair = obs.wet_pair_fraction if consecutive else None
        enough_rain = obs.rain_mm is not None and obs.rain_coverage >= cfg.min_grid_coverage
        enough_pair = pair is not None and obs.pair_coverage >= cfg.min_grid_coverage
        wet = enough_pair and pair is not None and pair >= cfg.wet_fraction
        checks = [
            Criterion(
                name="rain_grid_coverage",
                threshold=f">= {cfg.min_grid_coverage}",
                observed=obs.rain_coverage,
                met=enough_rain,
            ),
        ]
        # The atmospheric checks apply to onset candidates. Outside that window,
        # all evaluated criteria are rainfall based.
        atmos = obs.atmosphere
        onset_pending = self.onset is None and onset_window
        full = onset_pending and cfg.full_criteria.enabled and atmos is not None and atmos.complete
        mode = Mode.FULL_CRITERIA if full else Mode.RAINFALL_ONLY
        caveats = []
        if not enough_rain:
            caveats.append("Insufficient daily grid coverage")
        if onset_pending and not enough_pair:
            caveats.append("Insufficient overlapping rain observations for onset")
        if onset_pending and cfg.full_criteria.enabled and not full:
            caveats.append("Atmospheric inputs incomplete. Used rainfall-only onset criteria.")
        if self.onset is None:
            checks.extend(
                [
                    Criterion(
                        name="onset_date_window",
                        threshold=f"{cfg.onset_first} to {cfg.onset_last}",
                        observed=mmdd,
                        met=onset_window,
                    ),
                    Criterion(
                        name="onset_two_day_grid_coverage",
                        threshold=f">= {cfg.min_grid_coverage}",
                        observed=obs.pair_coverage if consecutive else None,
                        met=enough_pair,
                    ),
                    Criterion(
                        name="onset_fraction_wet_both_days",
                        threshold=f">= {cfg.wet_fraction} at >= {cfg.wet_mm} mm/day",
                        observed=pair,
                        met=wet if enough_pair else None,
                    ),
                ]
            )
        atmospheric_match = True
        if full and atmos is not None:
            wind = cfg.full_criteria
            for name, value, limit, op in (
                ("westerly_top_pressure_hpa", atmos.wind_top_hpa, wind.wind_top_hpa_max, "<="),
                ("westerly_850_knots", atmos.u850_knots, wind.u850_knots_min, ">="),
                ("outgoing_longwave_radiation_w_m2", atmos.olr_w_m2, wind.olr_w_m2_max, "<"),
            ):
                met = value is not None and (
                    value <= limit
                    if op == "<="
                    else value >= limit if op == ">=" else value < limit
                )
                atmospheric_match &= met
                checks.append(
                    Criterion(name=name, threshold=f"{op} {limit}", observed=value, met=met)
                )

        transition = tie = None
        if self.onset is None:
            if onset_window and enough_rain and wet and atmospheric_match:
                self.onset = obs.date
                phase, transition = Phase.ONSET, Phase.ONSET
                confidence = 0.90 if full else 0.80
            else:
                phase = Phase.PRE_ONSET
                confidence = 0.70 if not onset_window or (enough_rain and enough_pair) else 0.35
        elif self.withdrawn:
            phase, confidence = Phase.WITHDRAWAL, 0.75
        else:
            phase, confidence, tie, withdrawn = self._in_season(obs, mmdd, checks)
            if withdrawn:
                self.withdrawn = True
                transition = Phase.WITHDRAWAL
        if not enough_rain:
            confidence = min(confidence, 0.35)
        return PhaseResult(
            region=self.region,
            date=obs.date,
            phase=phase,
            rule_phase=phase,
            mode=mode,
            confidence=confidence,
            criteria=checks,
            caveats=caveats,
            onset_date=self.onset,
            days_since_onset=(obs.date - self.onset).days if self.onset else None,
            transition=transition,
            tie_candidate=tie,
        )

    def _in_season(
        self, obs: Evidence, mmdd: str, checks: list[Criterion]
    ) -> tuple[Phase, float, Phase | None, bool]:
        cfg = self.settings
        rain = obs.rain_mm if obs.rain_coverage >= cfg.min_grid_coverage else None
        gate = cfg.withdrawal_gate(self.region)
        dry = mmdd >= gate and rain is not None and rain < cfg.withdrawal_mm
        self.dry_days = self.dry_days + 1 if dry else 0
        checks.append(
            Criterion(
                name="withdrawal_dry_streak_days",
                threshold=f">= {cfg.withdrawal_days} after {gate}, < {cfg.withdrawal_mm} mm/day",
                observed=self.dry_days,
                met=self.dry_days >= cfg.withdrawal_days,
            )
        )
        if self.dry_days >= cfg.withdrawal_days:
            return Phase.WITHDRAWAL, 0.85, None, True
        in_window = cfg.activity_first <= mmdd <= cfg.activity_last
        z = obs.rainfall_z if in_window else None
        self.active_days = self.active_days + 1 if z is not None and z > cfg.active_z else 0
        self.break_days = self.break_days + 1 if z is not None and z < cfg.break_z else 0
        if in_window:
            checks.extend(
                [
                    Criterion(
                        name="regional_standardized_rainfall_anomaly",
                        threshold=f"> {cfg.active_z} or < {cfg.break_z}",
                        observed=z,
                        met=None if z is None else z > cfg.active_z or z < cfg.break_z,
                    ),
                    Criterion(
                        name="active_streak_days",
                        threshold=f">= {cfg.spell_days}",
                        observed=self.active_days,
                        met=self.active_days >= cfg.spell_days,
                    ),
                    Criterion(
                        name="break_streak_days",
                        threshold=f">= {cfg.spell_days}",
                        observed=self.break_days,
                        met=self.break_days >= cfg.spell_days,
                    ),
                ]
            )
        for phase, count in ((Phase.ACTIVE, self.active_days), (Phase.BREAK, self.break_days)):
            if count >= cfg.spell_days:
                return phase, 0.85, None, False
            if count == cfg.spell_days - 1:
                return Phase.NORMAL, 0.55, phase, False
        return Phase.NORMAL, (0.45 if in_window and z is None else 0.65), None, False


def combine(
    rule: PhaseResult, predicted: Phase | None, probability: float | None, settings: ForestSettings
) -> PhaseResult:
    if predicted is None or probability is None:
        return rule
    differs = predicted != rule.phase
    strong = differs and probability >= settings.disagreement_probability
    update: dict[str, object] = {
        "classifier_phase": predicted,
        "classifier_probability": probability,
        "disagreement": differs,
    }
    if strong:
        update.update(
            confidence=max(0, rule.confidence - 0.20),
            caveats=[*rule.caveats, "Classifier and rainfall rules disagree"],
        )
    if (
        predicted == rule.tie_candidate
        and probability >= settings.watch_probability
        and rule.confidence >= 0.55
    ):
        update["watch_phase"] = predicted
        update["decision"] = "classifier_watch"
        caveats = [*rule.caveats]
        if strong:
            caveats.append("Classifier and rainfall rules disagree")
        caveats.append("Classifier suggests a spell before the required persistence is confirmed")
        update["caveats"] = caveats
    return rule.model_copy(update=update)
