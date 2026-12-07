"""Compare candidate forecasts on the same observed district targets."""

from typing import Any

import numpy as np

from monsoon.prediction.baselines import Prediction
from monsoon.prediction.config import CANDIDATES, HEAVY_MM, LEADS
from monsoon.prediction.data import Samples


def scoreable(valid: np.ndarray, actual: np.ndarray, months: list[int]) -> np.ndarray:
    month = valid.astype("datetime64[M]").astype(int) % 12 + 1
    return np.isfinite(actual) & np.isin(month, months)


def _ratio(numerator: float, denominator: float) -> float | None:
    return float(numerator / denominator) if denominator else None


def metrics(
    forecast: np.ndarray,
    quantiles: np.ndarray,
    probability: np.ndarray,
    actual: np.ndarray,
    years: np.ndarray,
    alert: float,
) -> dict[str, Any]:
    errors = forecast - actual
    squared = np.square(errors)
    event = actual >= HEAVY_MM
    flagged = probability >= alert
    hits = int(np.sum(event & flagged))
    misses = int(np.sum(event & ~flagged))
    false = int(np.sum(~event & flagged))
    relative = _ratio(squared.sum(), np.square(actual - actual.mean()).sum())
    covered = (actual >= quantiles[:, 0]) & (actual <= quantiles[:, 2])
    return {
        "n": len(actual),
        "mae": float(np.abs(errors).mean()),
        "rmse": float(np.sqrt(squared.mean())),
        "r2": 1 - relative if relative is not None else None,
        "coverage_80": float(covered.mean()),
        "width_mm": float((quantiles[:, 2] - quantiles[:, 0]).mean()),
        "heavy_events": int(event.sum()),
        "heavy_hits": hits,
        "heavy_misses": misses,
        "heavy_false_alarms": false,
        "heavy_pod": _ratio(hits, hits + misses),
        "heavy_far": _ratio(false, hits + false),
        "heavy_csi": _ratio(hits, hits + misses + false),
        "heavy_brier": float(np.square(probability - event).mean()),
        "heavy_mae": float(np.abs(errors[event]).mean()) if event.any() else None,
        "mae_by_year": {
            str(year): float(np.abs(errors[years == year]).mean()) for year in np.unique(years)
        },
    }


def compare(
    samples: Samples,
    predictions: dict[str, Prediction],
    months: list[int],
    alert: float,
) -> list[dict[str, Any]]:
    observed = scoreable(samples.valid, samples.actual, months)
    for name, pred in predictions.items():
        finite = np.isfinite(pred.point) & np.isfinite(pred.quantiles).all(axis=-1)
        finite &= np.isfinite(pred.heavy_probability)
        if np.any(observed & ~finite):
            raise ValueError(f"{name} produced missing scores on observed evaluation targets")
    results = []
    for region in sorted(set(samples.region)):
        for lead in LEADS:
            j = lead - 1
            eligible = (samples.region == region) & observed[:, j]
            if not eligible.any():
                raise ValueError(f"No observed evaluation targets for {region}, lead {lead}")
            actual = samples.actual[eligible, j]
            years = samples.valid[eligible, j].astype("datetime64[Y]").astype(int) + 1970
            baseline = {
                key: float(np.abs(predictions[key].point[eligible, j] - actual).mean())
                for key in CANDIDATES[:2]
            }
            for name, pred in predictions.items():
                result = metrics(
                    pred.point[eligible, j],
                    pred.quantiles[eligible, j],
                    pred.heavy_probability[eligible, j],
                    actual,
                    years,
                    alert,
                )
                for kind, mae in baseline.items():
                    fraction = _ratio(result["mae"], mae)
                    result[f"skill_vs_{kind}"] = None if fraction is None else 1 - fraction
                results.append({"region": region, "lead": lead, "model": name, **result})
    return results


def choose(validation: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    winners: dict[str, dict[str, dict[str, Any]]] = {}
    for row in validation:
        region = winners.setdefault(row["region"], {})
        lead = str(row["lead"])
        candidate = (row["mae"], CANDIDATES.index(row["model"]))
        prior = region.get(lead)
        if prior is None or candidate < (prior["validation_mae"], CANDIDATES.index(prior["model"])):
            region[lead] = {
                "model": row["model"],
                "validation_mae": row["mae"],
                "validation_coverage_80": row["coverage_80"],
            }
    return winners
