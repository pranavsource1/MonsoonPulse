"""Tests for causal phase decisions and the detection artifact contract."""

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
import yaml
from shapely.geometry import box, mapping

from monsoon import __main__
from monsoon.detection.classifier import (
    apply_climatology,
    fit_climatology,
    model_inputs,
    reference_phase,
)
from monsoon.detection.config import load_detection_settings
from monsoon.detection.evidence import daily_indicators
from monsoon.detection.references import load_atmosphere, load_references
from monsoon.detection.rules import Atmosphere, Evidence, Mode, Phase, RuleEngine, combine

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings():
    return load_detection_settings(ROOT / "configs/detection.yaml")


def evidence(day, *, rain=12, pair=0.8, z=0.0, coverage=1.0, atmosphere=None):
    return Evidence(date.fromisoformat(day), rain, pair, coverage, coverage, z, atmosphere)


def test_onset_pair_tracks_the_same_wet_grid_centers(settings):
    values = np.array([[[3.0, 0.0]], [[0.0, 5.0]], [[0.0, 4.0]], [[np.nan, 5.0]]])
    grid = xr.DataArray(
        values,
        dims=("time", "lat", "lon"),
        coords={"time": pd.date_range("2025-05-10", periods=4), "lat": [10], "lon": [75, 75.25]},
    )
    mask = np.array([0, 1])
    daily = daily_indicators(grid, mask, mask, settings)
    assert daily["wet_pair_fraction"].iloc[1:].tolist() == [0.0, 0.5, 1.0]
    assert daily["pair_coverage"].iloc[-1] == 0.5
    assert pd.isna(daily["rain_mm"].iloc[-1])


def test_full_mode_and_honest_rainfall_fallback(settings):
    settings.full_criteria.enabled = True
    engine = RuleEngine("kerala", settings)
    early = engine.update(evidence("2025-05-10", atmosphere=Atmosphere(550, 18, 180)))
    assert early.phase == Phase.PRE_ONSET
    blocked = engine.update(evidence("2025-05-11", atmosphere=Atmosphere(550, 18, 200)))
    assert blocked.mode == Mode.FULL_CRITERIA
    assert blocked.phase == Phase.PRE_ONSET
    assert blocked.criteria[-1].met is False
    accepted = engine.update(evidence("2025-05-12", atmosphere=Atmosphere(550, 18, 190)))
    assert accepted.phase == Phase.ONSET
    assert accepted.days_since_onset == 0
    assert accepted.mode == Mode.FULL_CRITERIA

    insufficient = RuleEngine("kerala", settings)
    insufficient.update(evidence("2025-05-10"))
    missing = insufficient.update(evidence("2025-05-11", atmosphere=Atmosphere(550, 18)))
    assert missing.phase == Phase.ONSET
    assert missing.mode == Mode.RAINFALL_ONLY
    assert any("incomplete" in line for line in missing.caveats)
    assert all("westerly" not in item.name for item in missing.criteria)


def test_spells_need_consecutive_observations_and_hybrid_flags_disagreement(settings):
    engine = RuleEngine("karnataka", settings)
    engine.update(evidence("2025-06-01"))
    assert engine.update(evidence("2025-06-02")).phase == Phase.ONSET
    assert engine.update(evidence("2025-06-03", z=1.2)).phase == Phase.NORMAL
    two = engine.update(evidence("2025-06-04", z=1.3))
    assert two.phase == Phase.NORMAL
    assert two.tie_candidate == Phase.ACTIVE
    chosen = combine(two, Phase.ACTIVE, 0.95, settings.classifier)
    assert chosen.phase == Phase.NORMAL
    assert chosen.watch_phase == Phase.ACTIVE
    assert chosen.rule_phase == Phase.NORMAL
    assert chosen.decision == "classifier_watch"
    assert chosen.disagreement
    engine.update(evidence("2025-06-05", z=None))
    assert engine.update(evidence("2025-06-06", z=1.2)).phase == Phase.NORMAL
    assert engine.update(evidence("2025-06-07", z=1.3)).phase == Phase.NORMAL
    active = engine.update(evidence("2025-06-08", z=1.5))
    assert active.phase == Phase.ACTIVE
    conflict = combine(active, Phase.BREAK, 0.9, settings.classifier)
    assert conflict.phase == Phase.ACTIVE
    assert conflict.confidence < active.confidence
    engine.update(evidence("2025-06-09", z=-1.4))
    engine.update(evidence("2025-06-10", z=-1.4))
    assert engine.update(evidence("2025-06-11", z=-1.4)).phase == Phase.BREAK


def test_withdrawal_is_causal_and_resets_next_year(settings):
    engine = RuleEngine("kerala", settings)
    engine.update(evidence("2025-05-10"))
    assert engine.update(evidence("2025-05-12")).phase == Phase.PRE_ONSET
    assert engine.update(evidence("2025-05-13", coverage=0.2)).phase == Phase.PRE_ONSET
    assert engine.update(evidence("2025-05-14")).phase == Phase.ONSET
    start = date(2025, 10, 1)
    for i in range(5):
        result = engine.update(evidence((start + timedelta(days=i)).isoformat(), rain=0))
        assert result.phase == Phase.NORMAL
    end = engine.update(evidence("2025-10-06", rain=0))
    assert end.transition == Phase.WITHDRAWAL
    assert engine.update(evidence("2025-10-07")).phase == Phase.WITHDRAWAL
    assert engine.update(evidence("2026-01-01")).phase == Phase.PRE_ONSET
    with pytest.raises(ValueError, match="increasing"):
        engine.update(evidence("2026-01-01"))


def test_reference_anchors_and_causal_weather_features(settings):
    refs = load_references(ROOT / "data/reference/onset_dates.csv")
    reference = refs[("kerala", 2025)]
    assert str(reference.onset_date) == "2025-05-24"
    engine = RuleEngine("kerala", settings)
    before = engine.update(evidence("2025-05-23"))
    today = engine.update(evidence("2025-05-24", pair=0))
    assert reference_phase(before, reference) == Phase.PRE_ONSET
    assert reference_phase(today, reference) == Phase.ONSET
    assert today.phase == Phase.PRE_ONSET
    first = pd.date_range("2024-01-01", "2025-12-31")
    base = pd.Series(np.arange(len(first), dtype=float) % 13, index=first)
    fit = fit_climatology(base.loc["2024"], radius=7)
    features = pd.DataFrame(
        {"rain_mm": base, "activity_rain_mm": base, "wet_pair_fraction": 0.8}, index=first
    )
    original = model_inputs(apply_climatology(features, fit))
    features.loc["2025-08-01":, ["rain_mm", "activity_rain_mm"]] = 500
    changed = model_inputs(apply_climatology(features, fit))
    pd.testing.assert_frame_equal(original.loc[:"2025-07-31"], changed.loc[:"2025-07-31"])


def test_atmospheric_file_retains_missing_readings(tmp_path):
    path = tmp_path / "atmosphere.csv"
    path.write_text(
        "region,date,wind_top_hpa,u850_knots,olr_w_m2\nkerala,2025-05-24,500,16,\n",
        encoding="utf-8",
    )
    records = load_atmosphere(path)
    assert not records[("kerala", date(2025, 5, 24))].complete


def test_detection_end_to_end_with_synthetic_grid(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    cfg = yaml.safe_load((ROOT / "configs/data.yaml").read_text(encoding="utf-8"))
    cfg["paths"]["district_names"] = str(ROOT / "configs/district_names.yaml")
    cfg["study"].update(
        start_year=2000,
        end_year=2005,
        train_end_year=2003,
        validation_end_year=2004,
        pilot_states=["Kerala"],
    )
    data_cfg = tmp_path / "data.yaml"
    data_cfg.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    detection = yaml.safe_load((ROOT / "configs/detection.yaml").read_text(encoding="utf-8"))
    detection["classifier"].update(trees=6, min_prior_years=2)
    detector = tmp_path / "settings.yaml"
    detector.write_text(yaml.safe_dump(detection), encoding="utf-8")

    catalog = tmp_path / "data/reference/districts.geojson"
    catalog.parent.mkdir(parents=True)
    geometry = mapping(box(74.8, 9.9, 76.1, 10.4))
    catalog.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": geometry,
                        "properties": {"ST_NM": "Kerala", "DISTRICT": "Kozhikode"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    raw = tmp_path / "data/raw/rain"
    raw.mkdir(parents=True)
    for year in range(2000, 2006):
        dates = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        wet = (dates.month >= 6) & (dates.month <= 9)
        rain = np.where(wet, 4 + dates.dayofyear % 17 + year % 3, 0.0)
        grid = xr.Dataset(
            {
                "rain": (
                    ("time", "lat", "lon"),
                    np.broadcast_to(rain[:, None, None], (len(dates), 2, 2)),
                )
            },
            coords={"time": dates, "lat": [10.0, 10.25], "lon": [75.0, 75.25]},
        )
        grid.to_netcdf(raw / f"{year}.nc", engine="scipy")

    output = tmp_path / "reports"
    monkeypatch.setattr(
        "sys.argv",
        [
            "monsoon",
            "detect",
            "--config",
            str(data_cfg),
            "--settings",
            str(detector),
            "--references",
            str(ROOT / "data/reference/onset_dates.csv"),
            "--output",
            str(output),
        ],
    )
    __main__.main()
    assert "Evaluation:" in capsys.readouterr().out
    run = next(output.iterdir())
    phases = pd.read_parquet(run / "phases.parquet")
    oof = pd.read_parquet(run / "phase_oof.parquet")
    results = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert phases["mode"].eq(Mode.RAINFALL_ONLY).all()
    assert phases.loc[phases["transition"].eq("onset"), "criteria_json"].notna().all()
    assert set(oof["date"].dt.year) == {2002, 2003}
    assert oof["fit_through_year"].eq(oof["date"].dt.year - 1).all()
    assert results["regions"]["kerala"]["test_years"] == [2005]
    assert results["regions"]["kerala"]["test_onset_matches_available"] == 1
    assert (run / "detection_models.joblib").is_file()
