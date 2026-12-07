"""Train a class-weighted forest on rule labels and optional official onset anchors."""

from datetime import date

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

from monsoon.detection.config import DetectionSettings, ForestSettings
from monsoon.detection.references import ReferenceOnset
from monsoon.detection.rules import Atmosphere, Evidence, Phase, PhaseResult, RuleEngine, combine


def calendar_day(index: pd.DatetimeIndex) -> np.ndarray:
    # Use a leap year as the calendar reference so every month/day has a fixed slot.
    return pd.DatetimeIndex(pd.to_datetime(index.strftime("2000-%m-%d"))).dayofyear.to_numpy() - 1


def fit_climatology(rain: pd.Series, radius: int) -> pd.DataFrame:
    days = calendar_day(pd.DatetimeIndex(rain.index))
    values = rain.to_numpy(dtype=float)
    moments = np.full((366, 2), np.nan)
    for day in range(366):
        diff = np.abs(days - day)
        sample = values[(np.minimum(diff, 366 - diff) <= radius) & np.isfinite(values)]
        if len(sample) >= 2:
            moments[day] = sample.mean(), sample.std(ddof=1)
    return pd.DataFrame(
        moments, columns=["mean_mm", "std_mm"], index=pd.RangeIndex(366, name="calendar_day")
    )


def apply_climatology(weather: pd.DataFrame, climatology: pd.DataFrame) -> pd.DataFrame:
    daily = climatology.reindex(calendar_day(pd.DatetimeIndex(weather.index)))
    scale = daily["std_mm"].to_numpy()
    rain = weather["activity_rain_mm"].to_numpy()
    z = np.divide(
        rain - daily["mean_mm"].to_numpy(),
        scale,
        out=np.full(len(weather), np.nan),
        where=scale > 0,
    )
    return weather.assign(rainfall_z=z)


def model_inputs(weather: pd.DataFrame) -> pd.DataFrame:
    index = pd.DatetimeIndex(weather.index)
    rain = weather["rain_mm"]
    angle = 2 * np.pi * calendar_day(index) / 366
    return pd.DataFrame(
        {
            "calendar_sin": np.sin(angle),
            "calendar_cos": np.cos(angle),
            "rain_today_mm": rain,
            "rain_yesterday_mm": rain.shift(1),
            "rain_total_3d_mm": rain.rolling(3).sum(),
            "rain_total_7d_mm": rain.rolling(7).sum(),
            "rain_total_15d_mm": rain.rolling(15).sum(),
            "rainfall_z": weather["rainfall_z"],
            "wet_pair_fraction": weather["wet_pair_fraction"],
        },
        index=index,
    )


def as_optional(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def apply_rules(
    region: str,
    weather: pd.DataFrame,
    settings: DetectionSettings,
    atmosphere: dict[tuple[str, date], Atmosphere],
) -> list[PhaseResult]:
    engine = RuleEngine(region, settings)
    results = []
    fields = ["rain_mm", "wet_pair_fraction", "rain_coverage", "pair_coverage", "rainfall_z"]
    values = weather[fields].to_numpy(dtype=float)
    for stamp, (rain, wet_pair, rain_coverage, pair_coverage, z) in zip(
        pd.DatetimeIndex(weather.index), values, strict=True
    ):
        day = stamp.date()
        results.append(
            engine.update(
                Evidence(
                    date=day,
                    rain_mm=as_optional(rain),
                    wet_pair_fraction=as_optional(wet_pair),
                    rain_coverage=float(rain_coverage),
                    pair_coverage=float(pair_coverage),
                    rainfall_z=as_optional(z),
                    atmosphere=atmosphere.get((region, day)),
                )
            )
        )
    return results


def reference_phase(rule: PhaseResult, reference: ReferenceOnset | None) -> Phase:
    if reference is None:
        return rule.rule_phase
    if rule.date < reference.onset_date:
        return Phase.PRE_ONSET
    if rule.date == reference.onset_date:
        return Phase.ONSET
    if rule.rule_phase in {Phase.PRE_ONSET, Phase.ONSET}:
        return Phase.NORMAL
    return rule.rule_phase


def in_scope(time: pd.DatetimeIndex) -> np.ndarray:
    """Use May–November for training and reporting the phase overlaps."""
    return (time.month >= 5) & (time.month <= 11)


def fit_forest(
    inputs: pd.DataFrame, labels: pd.Series, settings: ForestSettings
) -> RandomForestClassifier | None:
    scope = in_scope(pd.DatetimeIndex(inputs.index)) & inputs["rain_today_mm"].notna()
    targets = labels.loc[scope]
    if targets.nunique() < 2:
        return None
    model = RandomForestClassifier(
        n_estimators=settings.trees,
        max_depth=settings.max_depth,
        min_samples_leaf=settings.min_leaf,
        class_weight="balanced_subsample",
        random_state=settings.seed,
        n_jobs=1,
    )
    model.fit(inputs.loc[scope], targets)
    return model


def apply_forest(
    inputs: pd.DataFrame,
    rules: list[PhaseResult],
    model: RandomForestClassifier | None,
    settings: ForestSettings,
) -> list[PhaseResult]:
    if model is None:
        return rules
    scope = in_scope(pd.DatetimeIndex(inputs.index)) & inputs["rain_today_mm"].notna()
    positions = np.flatnonzero(scope)
    if not len(positions):
        return rules
    probabilities = model.predict_proba(inputs.iloc[positions])
    choices = probabilities.argmax(axis=1)
    results = list(rules)
    for pos, choice, probability in zip(positions, choices, probabilities.max(axis=1), strict=True):
        results[pos] = combine(
            rules[pos], Phase(model.classes_[choice]), float(probability), settings
        )
    return results


def targets_for(
    region: str,
    rules: list[PhaseResult],
    references: dict[tuple[str, int], ReferenceOnset],
    index: pd.DatetimeIndex,
) -> pd.Series:
    return pd.Series(
        [reference_phase(rule, references.get((region, rule.date.year))).value for rule in rules],
        index=index,
        dtype="string",
    )
