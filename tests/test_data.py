"""Synthetic fixtures for Phase 1 tests only."""

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from shapely.geometry import box, mapping

from monsoon import __main__
from monsoon.config import load_config
from monsoon.data.aggregation import District, DistrictAggregator, load_catalog, neighbors
from monsoon.data.features import build_features, rainfall_history
from monsoon.data.pipeline import run_data
from monsoon.data.sources import ImdSource, SourceError

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/data.yaml"


def feature(state, district, polygon):
    return {
        "type": "Feature",
        "geometry": mapping(polygon),
        "properties": {"ST_NM": state, "DISTRICT": district},
    }


@pytest.fixture
def data_config(tmp_path):
    config = load_config(CONFIG, tmp_path)
    config.paths.district_names = ROOT / "configs/district_names.yaml"
    config.paths.boundaries.parent.mkdir(parents=True)
    polygons = [
        feature("Karnataka", "Mysore", box(74.9, 10, 75.1, 12)),
        feature("Kerala", "Calicut", box(75.1, 10, 75.4, 12)),
        feature("Kerala", "No grid center", box(75.1, 12, 75.4, 12.1)),
        feature("", "", box(75.1, 13, 75.4, 14)),
    ]
    config.paths.boundaries.write_text(
        json.dumps({"type": "FeatureCollection", "features": polygons}), encoding="utf-8"
    )
    return config


def save_netcdf(root, year, *, complete=True, units="mm", variable="rain", engine="h5netcdf"):
    dates = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    if not complete:
        dates = dates[:-1]
    values = np.full((len(dates), 2, 2), 12.0)
    values[0, :, :] = [[2.0, 5.0], [8.0, -999.0]]
    values[1, :, :] = [[-1.0, 4.0], [1200.0, 2.0]]
    dataset = xr.Dataset(
        {
            {"rain": "RAINFALL", "tmax": "TMX", "tmin": "TMN"}[variable]: (
                ("TIME", "LATITUDE", "LONGITUDE"),
                values,
                {"units": units},
            )
        },
        coords={"TIME": dates, "LATITUDE": [10.5, 11.5], "LONGITUDE": [75.0, 75.25]},
    )
    folder = root / variable
    folder.mkdir(parents=True, exist_ok=True)
    dataset.to_netcdf(folder / f"{year}.nc", engine=engine)


def test_spatial_aggregation_coverage_and_flags(data_config):
    save_netcdf(data_config.paths.raw, 2000)
    catalog = load_catalog(
        data_config.paths.boundaries, data_config.paths.district_names, data_config.boundaries
    )
    assert len(catalog.unmatched) == 1
    assert len(catalog.aliases_applied) == 2
    assert neighbors(catalog.districts)["karnataka/mysuru"] == ["kerala/kozhikode"]
    assert len(catalog.select(["all"])) == 3
    with pytest.raises(ValueError, match="puducherry"):
        catalog.select(["Pondicherry"])
    grid = ImdSource(data_config.paths.raw, data_config.imd).load_year("rain", 2000).values
    result = DistrictAggregator(catalog.districts, data_config.quality).aggregate(grid, "rain")
    mysuru = result.loc[result["district_id"].eq("karnataka/mysuru")]
    weights = np.cos(np.deg2rad([10.5, 11.5]))
    assert mysuru.iloc[0]["rain"] == pytest.approx(np.average([2, 8], weights=weights))
    assert mysuru.iloc[1]["rain"] == pytest.approx(1200)
    assert mysuru.iloc[1]["rain_flagged_cells"] == 2
    kozhikode = result.loc[result["district_id"].eq("kerala/kozhikode")]
    assert kozhikode.iloc[0]["rain"] == 5
    assert kozhikode.iloc[0]["rain_valid_cells"] == 1
    assert result.loc[result["district_id"].eq("kerala/no-grid-center"), "rain"].isna().all()


def test_manual_sources_validate_daily_coverage_and_units(data_config):
    source = ImdSource(data_config.paths.raw, data_config.imd)
    assert source.capabilities().historical
    assert not source.capabilities().provisional
    with pytest.raises(SourceError, match="Missing rain 2000"):
        source.load_year("rain", 2000)
    save_netcdf(data_config.paths.raw, 2000, complete=False)
    with pytest.raises(SourceError, match="every day"):
        source.load_year("rain", 2000)
    save_netcdf(data_config.paths.raw, 2000, units="kg m-2 s-1")
    with pytest.raises(SourceError, match="Unexpected rain units"):
        source.load_year("rain", 2000)


def test_as_of_interpolation_uses_closed_short_gaps_only():
    rain = pd.Series([2.0, np.nan, np.nan, 8.0, np.nan, np.nan, np.nan, 16.0, np.nan])
    history = rainfall_history(rain, 2)
    assert np.isnan(history[2, 1])
    assert history[3, 2] == 4.0
    assert history[3, 1] == 6.0
    assert np.isnan(history[7, 1:4]).all()
    assert np.isnan(history[8, 0])


def test_future_rain_does_not_change_training_statistics_or_past_features(data_config):
    dates = pd.date_range("2018-01-01", "2022-01-02", freq="D")
    north = pd.DataFrame(
        {"date": dates, "state": "Karnataka", "district": "Mysuru", "district_id": "ka/mysuru"}
    ).assign(rain=1.0)
    south = north.assign(state="Kerala", district="Kozhikode", district_id="kl/kozhikode", rain=2.0)
    base = pd.concat([north, south], ignore_index=True)
    graph = {"ka/mysuru": ["kl/kozhikode"], "kl/kozhikode": ["ka/mysuru"]}
    before = build_features(base, data_config.study, data_config.quality, graph)
    future = base["date"].ge("2020-01-01")
    base.loc[future, "rain"] = 999.0
    after = build_features(base, data_config.study, data_config.quality, graph)
    pd.testing.assert_frame_equal(before.climatology, after.climatology)
    assert before.scaler == after.scaler
    pd.testing.assert_frame_equal(
        before.rows.loc[before.rows["date"].lt("2020-01-01")],
        after.rows.loc[after.rows["date"].lt("2020-01-01")],
    )
    day = after.rows.loc[
        after.rows["district_id"].eq("ka/mysuru") & after.rows["date"].eq("2019-06-03")
    ].iloc[0]
    assert day["rain_sum_3d_mm"] == 3
    assert day["neighbor_rain_mean_mm"] == 2
    assert day["rain_anomaly_mm"] == 0
    assert bool(day["jjas"])
    assert set(after.rows["split"].unique()) == {"train", "validation", "test"}


def test_pipeline_emits_observations_features_and_quality(data_config):
    save_netcdf(data_config.paths.raw, 2000)
    save_netcdf(data_config.paths.raw, 2000, units="C", variable="tmax", engine="scipy")
    data_config.study.end_year = 2000
    manifest = run_data(data_config, CONFIG, data_config.study.pilot_states)
    scope = data_config.paths.processed / manifest["run_id"]
    report = data_config.paths.reports / manifest["run_id"]
    features = pd.read_parquet(scope / "features.parquet")
    assert manifest["observations"] == 3 * 366
    assert manifest["variables_available"] == ["rain", "tmax"]
    assert "tmax_anomaly_c" in features
    assert "tmin_c" not in features
    assert (scope / "district_daily.parquet").is_file()
    assert (scope / "climatology.parquet").is_file()
    assert (scope / "scaler.json").is_file()
    details = json.loads((report / "quality.json").read_text(encoding="utf-8"))
    empty = [
        r
        for r in details["district_year_quality"]
        if r["district_id"] == "kerala/no-grid-center" and r["variable"] == "rain"
    ][0]
    assert empty["missing_pct"] == 100
    assert empty["grid_cells"] == 0
    assert "tmin 2000 unavailable" in (report / "quality.md").read_text(encoding="utf-8")


def test_cli_explains_missing_boundaries(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["monsoon", "data", "--config", str(CONFIG)])
    with pytest.raises(SystemExit, match="1"):
        __main__.main()
    assert "District boundary file is missing" in capsys.readouterr().err


def test_temperature_overlapping_cells_recover_a_district_without_a_center(data_config):
    # The polygon overlaps the two cell widths in a 1:3 ratio but contains neither center.
    district = District("karnataka/small", "Karnataka", "Small", box(75.25, 10.1, 76.25, 10.4))
    grid = xr.DataArray(
        np.array([[[12.0, 20.0]], [[np.nan, 20.0]], [[12.0, np.nan]]]),
        dims=["time", "lat", "lon"],
        coords={"time": pd.date_range("2000-01-01", periods=3), "lat": [10.0], "lon": [75.0, 76.0]},
    )
    rows = DistrictAggregator([district], data_config.quality).aggregate(grid, "tmin")
    assert rows.iloc[0]["tmin"] == pytest.approx(18.0)
    assert rows.iloc[0]["tmin_cells"] == 2
    assert rows.iloc[1]["tmin"] == pytest.approx(20.0)
    assert np.isnan(rows.iloc[2]["tmin"])


def test_imd_timeout_preserves_manual_fallback(data_config, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("imdlib", 1)

    monkeypatch.setattr("monsoon.data.sources.subprocess.run", timeout)
    source = ImdSource(data_config.paths.raw, data_config.imd, download=True)
    with pytest.raises(SourceError, match="manual.*2000"):
        source.load_year("rain", 2000)
    assert not (data_config.paths.raw / "rain" / "2000.grd").exists()
