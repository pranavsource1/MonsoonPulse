"""IMD artifact replay and optional Open-Meteo provisional inputs."""

import hashlib
import json
from datetime import date, datetime, time, timedelta
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import Protocol
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from pydantic import BaseModel, Field, ValidationError, model_validator

from monsoon.agents.settings import AgentSettings
from monsoon.agents.state import DistrictInfo, FeatureRow, Plan, Snapshot
from monsoon.config import load_config
from monsoon.data.aggregation import District, load_catalog, neighbors
from monsoon.data.features import build_issue_features
from monsoon.data.pipeline import sha256
from monsoon.detection.rules import PhaseResult
from monsoon.prediction.data import NUMERIC, load_features, read_manifest, region_key


class WeatherUnavailable(RuntimeError):
    """A validated issue-day snapshot could not be produced."""


class WeatherSource(Protocol):
    def fetch(self, plan: Plan, now: datetime) -> Snapshot: ...

    def archived(self, plan: Plan, now: datetime, *, earlier: bool = False) -> Snapshot: ...


def latest_artifact(root: Path, manifest: str) -> Path:
    matches = sorted(root.glob(f"*/{manifest}"))
    if not matches:
        raise WeatherUnavailable(f"No compatible artifact found under {root}.")
    return matches[-1].parent


def _stamp(day: date, zone: ZoneInfo) -> datetime:
    # Daily products are date indexed. This timestamp is the end of that coverage day.
    return datetime.combine(day, time.max, tzinfo=zone)


def _rows(frame: pd.DataFrame) -> list[FeatureRow]:
    rows = []
    for item in frame.to_dict("records"):
        values = {
            name: float(item[name]) if name in item and pd.notna(item[name]) else None
            for name in NUMERIC
        }
        rows.append(
            FeatureRow(
                district_id=str(item["district_id"]),
                region=str(item["region"]),
                date=pd.Timestamp(item["date"]).date(),
                phase=str(item["phase"]),
                features=values,
            )
        )
    return rows


class DailyFeed(BaseModel):
    time: list[date]
    precipitation_sum: list[float | None]
    temperature_2m_max: list[float | None]
    temperature_2m_min: list[float | None]

    @model_validator(mode="after")
    def aligned(self) -> "DailyFeed":
        if any(
            len(column) != len(self.time)
            for column in (
                self.precipitation_sum,
                self.temperature_2m_max,
                self.temperature_2m_min,
            )
        ):
            raise ValueError("Daily feed columns do not align")
        return self


class FeedResponse(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    daily_units: dict[str, str]
    daily: DailyFeed


class ArchiveWeather:
    def __init__(self, settings: AgentSettings, data_run: Path, phase_run: Path) -> None:
        self.settings = settings
        self.data_run = data_run
        self.phase_run = phase_run
        self.data = load_config(settings.data_config, Path.cwd())
        self.manifest = read_manifest(data_run, "manifest.json")
        self.zone = ZoneInfo(settings.timezone)
        self._feed_lock = Lock()
        self._feed_date: date | None = None
        self._points: dict[str, tuple[pd.DataFrame, str]] = {}

    @cached_property
    def districts(self) -> list[DistrictInfo]:
        frame = pd.read_parquet(
            self.data_run / "features.parquet", columns=["district_id", "district", "state"]
        ).drop_duplicates()
        return sorted(
            [
                DistrictInfo(id=str(row.district_id), name=str(row.district), state=str(row.state))
                for row in frame.itertuples(index=False)
            ],
            key=lambda item: item.id,
        )

    @cached_property
    def _features(self) -> pd.DataFrame:
        return load_features(
            self.data_run, self.phase_run, self.manifest["states"], include_test=True
        )

    @cached_property
    def _phase_rows(self) -> pd.DataFrame:
        return pd.read_parquet(self.phase_run / "phases.parquet")

    @cached_property
    def _geo(self) -> dict[str, District]:
        cfg = self.data
        catalog = load_catalog(cfg.paths.boundaries, cfg.paths.district_names, cfg.boundaries)
        return {item.id: item for item in catalog.districts}

    @cached_property
    def _neighbors(self) -> dict[str, list[str]]:
        return neighbors(list(self._geo.values()), for_districts={d.id for d in self.districts})

    @cached_property
    def _hashes(self) -> dict[str, str]:
        return {
            "imd_data": self.manifest["data_sha256"],
            "phase_manifest": sha256(self.phase_run / "metrics.json"),
        }

    def _phase(self, scope: str, day: date) -> PhaseResult | None:
        table = self._phase_rows
        for region in dict.fromkeys([scope, scope.split("/")[0]]):
            matches = table.loc[table["region"].eq(region) & table["date"].eq(pd.Timestamp(day))]
            if matches.empty:
                continue
            fields = matches.iloc[0][
                list(
                    PhaseResult.model_fields.keys()
                    - {
                        "criteria",
                        "caveats",
                        "tie_candidate",
                    }
                )
            ]
            parsed = {key: None if pd.isna(value) else value for key, value in fields.items()}
            parsed["date"] = day
            parsed["criteria"] = json.loads(matches.iloc[0]["criteria_json"])
            parsed["caveats"] = json.loads(matches.iloc[0]["caveats_json"])
            return PhaseResult.model_validate(parsed)
        return None

    def archived(self, plan: Plan, now: datetime, *, earlier: bool = False) -> Snapshot:
        if not earlier and not (
            self.manifest["years"][0] <= plan.issue_date.year <= self.manifest["years"][1]
        ):
            raise WeatherUnavailable("The IMD archive does not cover this year.")
        table = self._features
        scope = table.loc[table["district_id"].isin(plan.districts)]
        candidate = scope.loc[scope["date"].le(pd.Timestamp(plan.issue_date)), "date"].max()
        if pd.isna(candidate) or (candidate.date() != plan.issue_date and not earlier):
            raise WeatherUnavailable("There is no archived issue-day snapshot for this date.")
        issue = candidate.date()
        start = candidate - pd.Timedelta(days=self.settings.history_days - 1)
        keep = scope.loc[scope["date"].between(start, candidate)]
        if set(keep.loc[keep["date"].eq(candidate), "district_id"]) != set(plan.districts):
            raise WeatherUnavailable(
                "The archived snapshot does not cover the requested districts."
            )
        notes = ["Historical IMD data. This run is a replay."]
        if issue.year <= self.manifest["train_end_year"]:
            notes.append("The saved models may have been trained after this historical issue date.")
        return Snapshot(
            region=plan.region,
            issue_date=issue,
            observed_at=_stamp(issue, self.zone),
            loaded_at=now,
            source="IMD_ARCHIVE",
            freshness="current",
            historical=True,
            hashes=self._hashes,
            rows=_rows(keep),
            phase=self._phase(plan.region, issue),
            notes=notes,
        )

    def fetch(self, plan: Plan, now: datetime) -> Snapshot:
        try:
            exact = self.archived(plan, now)
        except WeatherUnavailable:
            if plan.issue_date != now.astimezone(self.zone).date() - timedelta(days=1):
                raise
        else:
            if plan.explicit_date:
                return exact
            return exact.model_copy(
                update={
                    "historical": False,
                    "notes": ["IMD gridded data for the latest completed day."],
                }
            )
        if not self.settings.open_meteo.enabled:
            raise WeatherUnavailable("Provisional Open-Meteo data is disabled.")
        return self._provisional(plan, now)

    def _provisional(self, plan: Plan, now: datetime) -> Snapshot:
        requested = set(plan.districts)
        # Concurrent cards share validated point histories for the completed local day.
        with self._feed_lock:
            if self._feed_date != plan.issue_date:
                self._points.clear()
                self._feed_date = plan.issue_date
            points = requested | {
                other for district in requested for other in self._neighbors.get(district, [])
            }
            missing = sorted(points.difference(self._points))
            start = plan.issue_date - timedelta(days=self.settings.open_meteo.past_days - 1)
            for offset in range(0, len(missing), 45):
                batch = missing[offset : offset + 45]
                frames, digest = fetch_open_meteo(
                    [self._geo[key] for key in batch], start, plan.issue_date, self.settings
                )
                for key, frame in zip(batch, frames, strict=True):
                    if pd.notna(frame["rain"].iloc[-1]):
                        self._points[key] = (frame, digest)
            if not requested.issubset(self._points):
                raise WeatherUnavailable("The provisional issue day has missing district rainfall.")
            pieces = [self._points[key][0] for key in sorted(points) if key in self._points]
            fingerprints = sorted({self._points[key][1] for key in points if key in self._points})
        frame = build_issue_features(
            pd.concat(pieces, ignore_index=True), self.data.quality, self._neighbors
        )
        frame = frame.loc[frame["district_id"].isin(requested)].copy()
        frame["region"] = frame["state"].map(region_key)
        frame["phase"] = "unknown"
        return Snapshot(
            region=plan.region,
            issue_date=plan.issue_date,
            observed_at=_stamp(plan.issue_date, self.zone),
            loaded_at=now,
            source="OPEN_METEO_PROVISIONAL",
            freshness="provisional",
            historical=False,
            hashes={"open_meteo": hashlib.sha256("|".join(fingerprints).encode()).hexdigest()},
            rows=_rows(frame),
            notes=[
                "Open-Meteo supplies a provisional daily estimate at one point per district. "
                "A monsoon phase assessment requires the dated IMD rainfall grid."
            ],
        )


def fetch_open_meteo(
    districts: list[District],
    start: date,
    end: date,
    settings: AgentSettings,
) -> tuple[list[pd.DataFrame], str]:
    points = [item.geometry.representative_point() for item in districts]
    try:
        response = requests.get(
            str(settings.open_meteo.url),
            params={
                "latitude": ",".join(f"{point.y:.5f}" for point in points),
                "longitude": ",".join(f"{point.x:.5f}" for point in points),
                "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min",
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "timezone": settings.timezone,
                "precipitation_unit": "mm",
                "temperature_unit": "celsius",
            },
            timeout=(3, settings.open_meteo.timeout_seconds),
        )
        response.raise_for_status()
        payload = response.json()
        values = payload if isinstance(payload, list) else [payload]
        feeds = [FeedResponse.model_validate(item) for item in values]
        dates = pd.date_range(start, end)
        frames = []
        for district, point, feed in zip(districts, points, feeds, strict=True):
            if abs(feed.latitude - point.y) > 1 or abs(feed.longitude - point.x) > 1:
                raise ValueError("Feed locations differ from requested districts")
            units = feed.daily_units
            if (
                units.get("precipitation_sum") != "mm"
                or units.get("temperature_2m_max") != "°C"
                or units.get("temperature_2m_min") != "°C"
                or not pd.DatetimeIndex(feed.daily.time).equals(dates)
            ):
                raise ValueError("Feed dates or units differ from requested values")
            frame = pd.DataFrame(
                {
                    "district_id": district.id,
                    "district": district.name,
                    "state": district.state,
                    "date": dates,
                    "rain": feed.daily.precipitation_sum,
                    "tmax": feed.daily.temperature_2m_max,
                    "tmin": feed.daily.temperature_2m_min,
                }
            ).astype({"rain": "float64", "tmax": "float64", "tmin": "float64"})
            if frame["rain"].lt(0).any() or frame["rain"].isin([float("inf")]).any():
                raise ValueError("Feed rainfall contains impossible values")
            for column in ("tmax", "tmin"):
                frame[column] = frame[column].where(frame[column].between(-90, 65))
            frames.append(frame)
        digest = hashlib.sha256(response.content).hexdigest()
        return frames, digest
    except (requests.RequestException, ValueError, ValidationError) as exc:
        raise WeatherUnavailable(
            "Open-Meteo could not deliver a validated daily snapshot."
        ) from exc
