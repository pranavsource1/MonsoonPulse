"""Forecast chronology, probability outputs, and model registry contract."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from monsoon.prediction.baselines import Persistence, Preprocessor
from monsoon.prediction.config import LEADS, rain_category
from monsoon.prediction.data import BASE_VARIABLES, NUMERIC, build_samples, load_features
from monsoon.prediction.metrics import metrics
from monsoon.prediction.pipeline import evaluate, train
from monsoon.prediction.runtime import PredictionEngine

ROOT = Path(__file__).resolve().parents[1]


def test_calendar_alignment_and_split_boundary():
    days = pd.date_range("2015-12-15", "2016-01-20")
    frame = pd.DataFrame(
        {
            "date": list(days) * 2,
            "district_id": np.repeat(["one", "two"], len(days)),
            "region": "test",
            "rain_observed_mm": np.arange(2 * len(days), dtype=float),
        }
    )
    inputs = np.arange(len(frame), dtype=np.float32).reshape(-1, 1)
    before = build_samples(frame, inputs, 2015, 2015, [12], 3, complete_targets=True)
    assert (before.valid.astype("datetime64[Y]").astype(int) + 1970 == 2015).all()
    assert np.array_equal(before.actual, before.rows[:, None] + np.array(LEADS))
    after = build_samples(frame, inputs, 2016, 2016, [1], 3, complete_targets=False)
    assert pd.Timestamp(after.issue[0]) == pd.Timestamp("2016-01-01")
    np.testing.assert_array_equal(after.sequences(np.array([0]))[0, :, 0], [15, 16, 17])
    assert np.isnan(after.actual).any()


def test_metrics_and_imd_category_edges():
    assert [rain_category(x) for x in (64.4, 64.5, 115.5, 115.6, 204.4, 204.5)] == [
        "below_heavy",
        "heavy",
        "heavy",
        "very_heavy",
        "very_heavy",
        "extremely_heavy",
    ]
    with pytest.raises(ValueError, match="nonnegative"):
        rain_category(float("nan"))
    out = metrics(
        np.array([75, 60, 1, 2]),
        np.array([[70, 75, 80], [50, 60, 80], [0, 1, 5], [0, 2, 10]]),
        np.array([0.6, 0.1, 0.5, 0.1]),
        np.array([75, 70, 0, 0]),
        np.array([2020, 2020, 2021, 2021]),
        alert=0.2,
    )
    assert out["mae"] == 3.25
    assert out["coverage_80"] == 1
    assert out["heavy_pod"] == 0.5
    assert out["heavy_far"] == 0.5
    assert out["heavy_csi"] == pytest.approx(1 / 3)
    assert out["mae_by_year"] == {"2020": 5, "2021": 1.5}


def weather_fixture() -> pd.DataFrame:
    dates = pd.date_range("2012-01-01", "2017-12-31")
    season = 1 + np.sin(dates.dayofyear.to_numpy() / 52)
    rain = (dates.dayofyear.to_numpy() % 11) * season
    rain[dates.dayofyear.to_numpy() % 23 == 0] += 70
    rows = pd.DataFrame(
        {
            "date": dates,
            "district_id": "karnataka/mysuru",
            "state": "Karnataka",
            "region": "karnataka",
            "phase": "normal",
            "rain_observed_mm": rain,
            "tmax_c": 27 + season,
            "tmin_c": 15 + season,
        }
    )
    for feature in NUMERIC:
        if feature not in rows:
            rows[feature] = rows.groupby("district_id")["rain_observed_mm"].shift(1)
    rows["split"] = np.select(
        [dates.year <= 2015, dates.year <= 2016], ["train", "validation"], default="test"
    )
    return rows


def test_preprocessing_ignores_precomputed_anomalies_and_test_values():
    frame = weather_fixture()
    frame["rain_anomaly_mm"] = 1_000_000
    train_rows = frame["date"].dt.year.le(2015)
    fitted = Preprocessor.fit(frame.loc[train_rows])
    assert fitted.means["rain_anomaly"] == pytest.approx(0)
    initial = fitted.transform(frame.loc[train_rows])
    frame.loc[~train_rows, list(BASE_VARIABLES)] = 900
    np.testing.assert_array_equal(initial, fitted.transform(frame.loc[train_rows]))
    train_set = build_samples(
        frame, fitted.transform(frame), 2012, 2015, [6], 3, complete_targets=True
    )
    persistence = Persistence.fit(train_set).predict(train_set)
    np.testing.assert_array_equal(persistence.point[:, 0], train_set.last_rain)
    assert np.isfinite(persistence.quantiles).all()


@pytest.fixture
def inputs(tmp_path):
    data = tmp_path / "preprocessed"
    phase = tmp_path / "detection"
    data.mkdir()
    phase.mkdir()
    annual = {str(year): f"input-{year}" for year in range(2012, 2018)}
    meta = {
        "years": [2012, 2017],
        "train_end_year": 2015,
        "validation_end_year": 2016,
        "states": ["Karnataka"],
        "data_sha256": "fixture",
        "input_sha256": {"boundaries": "fixture", **{f"rain/{y}": h for y, h in annual.items()}},
    }
    detections = {
        "start_year": 2012,
        "end_year": 2017,
        "validation_through_year": 2016,
        "input_sha256": {"boundaries": "fixture", "rain_by_year": annual},
        "regions": {"karnataka": {"training_through_year": 2015}},
    }
    (data / "manifest.json").write_text(json.dumps(meta), encoding="utf-8")
    (phase / "metrics.json").write_text(json.dumps(detections), encoding="utf-8")
    frame = weather_fixture()
    frame.drop(columns=["phase", "region", "days_since_onset"]).to_parquet(
        data / "features.parquet"
    )
    dates = frame[["date", "region", "phase", "days_since_onset", "split"]]
    oof = dates[dates["date"].dt.year.between(2013, 2015)].copy()
    oof["fit_through_year"] = oof["date"].dt.year - 1
    oof.to_parquet(phase / "phase_oof.parquet")
    dates.to_parquet(phase / "phases.parquet")
    cfg = yaml.safe_load((ROOT / "configs/models.yaml").read_text(encoding="utf-8"))
    cfg.update(
        cv_years=[2014, 2015],
        sequence_days=3,
        threads=1,
        issue_months=[6, 7],
        score_months=[6, 7],
        rf=[{"trees": 3, "max_depth": 4, "min_leaf": 2}],
        xgb=[{"trees": 3, "max_depth": 2, "learning_rate": 0.1}],
        lstm=[{"hidden": 4, "epochs": 1, "learning_rate": 0.01, "batch_size": 32}],
    )
    settings = tmp_path / "models.yaml"
    settings.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return data, phase, settings


def test_pilot_workflow_and_registry_round_trip(inputs, tmp_path):
    data, phase, settings = inputs
    dev = load_features(data, phase, ["Karnataka"])
    assert dev["date"].dt.year.max() == 2016
    assert dev.loc[dev["date"].dt.year.eq(2012), "phase"].eq("unknown").all()
    assert dev.loc[dev["date"].dt.year.eq(2013), "phase"].eq("normal").all()
    registry = tmp_path / "models/registry.json"
    assert train(data, phase, settings, ["all"], registry) == registry
    result = json.loads(registry.read_text(encoding="utf-8"))
    assert "test_metrics" not in result
    assert set(result["selected_by_region_and_lead"]["karnataka"]) == {str(i) for i in LEADS}
    assert len(result["training_cv"]["xgb"][0]["fold_mae"]) == 2
    output = evaluate(registry, data, phase, tmp_path / "reports")
    evaluation = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    assert evaluation["test_years"] == [2017, 2017]
    assert len(evaluation["test_metrics"]) == 35
    selection = result["selected_by_region_and_lead"]["karnataka"]
    for score in evaluation["selected_test_metrics"]:
        assert score["model"] == selection[str(score["lead"])]["model"]
        assert 0 <= score["coverage_80"] <= 1
    with pytest.raises(ValueError, match="already exists"):
        evaluate(registry, data, phase, tmp_path / "reports")
    engine = PredictionEngine(registry)
    forecast = engine.forecast(dev.tail(15))
    assert [day.lead for day in forecast] == list(LEADS)
    assert all(day.low_mm <= day.median_mm <= day.high_mm for day in forecast)
    assert all(0 <= day.heavy_probability <= 1 for day in forecast)
    assert forecast[-1].valid_date.isoformat() == "2017-01-07"
