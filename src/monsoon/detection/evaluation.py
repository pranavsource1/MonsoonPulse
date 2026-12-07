"""Evaluate phase labels and independently compare official onset dates."""

from typing import Any

import pandas as pd
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

from monsoon.detection.classifier import in_scope
from monsoon.detection.references import ReferenceOnset
from monsoon.detection.rules import Phase, PhaseResult

PHASE_NAMES = [phase.value for phase in Phase]


def classification_metrics(truth: pd.Series, forecast: pd.Series) -> dict[str, Any]:
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, forecast, labels=PHASE_NAMES, zero_division=0
    )
    return {
        "per_phase": {
            phase: {
                "precision": float(p) if n else None,
                "recall": float(r) if n else None,
                "f1": float(score) if n else None,
                "support": int(n),
            }
            for phase, p, r, score, n in zip(
                PHASE_NAMES, precision, recall, f1, support, strict=True
            )
        },
        "confusion_matrix": confusion_matrix(truth, forecast, labels=PHASE_NAMES).tolist(),
    }


def test_metrics(phases: pd.DataFrame, train_end: int, validation_end: int) -> dict[str, Any]:
    index = pd.DatetimeIndex(phases.index)
    test = phases.loc[(index.year > validation_end) & in_scope(index)]
    comparable = test.loc[test["classifier_phase"].notna()]
    truth = comparable["target_phase"]
    test_years = sorted(int(year) for year in pd.DatetimeIndex(test.index).year.unique())
    return {
        "training_through_year": train_end,
        "test_years": test_years,
        "test_season_days": len(test),
        "classifier_days": len(comparable),
        "classifier_rule_agreement": (
            float(comparable["classifier_phase"].eq(comparable["rule_phase"]).mean())
            if len(comparable)
            else None
        ),
        "phase_labels": PHASE_NAMES,
        "rules": classification_metrics(truth, comparable["rule_phase"]) if len(truth) else None,
        "classifier": (
            classification_metrics(truth, comparable["classifier_phase"]) if len(truth) else None
        ),
        "hybrid": classification_metrics(truth, comparable["phase"]) if len(truth) else None,
    }


def onset_comparison(
    region: str,
    first_year: int,
    last_year: int,
    results: list[PhaseResult],
    references: dict[tuple[str, int], ReferenceOnset],
    train_end: int,
    validation_end: int,
) -> list[dict[str, Any]]:
    detected = {item.date.year: item.date for item in results if item.transition == Phase.ONSET}
    comparisons = []
    for year in range(first_year, last_year + 1):
        result = detected.get(year)
        reference = references.get((region, year))
        official = reference.onset_date if reference else None
        comparisons.append(
            {
                "region": region,
                "year": year,
                "split": (
                    "train"
                    if year <= train_end
                    else "validation" if year <= validation_end else "test"
                ),
                "detected_onset": result.isoformat() if result else None,
                "imd_onset": official.isoformat() if official else None,
                "error_days": (result - official).days if result and official else None,
                "reference_source": reference.source_url if reference else None,
            }
        )
    return comparisons
