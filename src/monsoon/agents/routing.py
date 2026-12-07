"""Resolve a structured request or a small English weather query without an LLM."""

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from monsoon.agents.state import DistrictInfo, Intent, Plan, WeatherRequest
from monsoon.data.aggregation import name_key
from monsoon.prediction.data import region_key

ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


class RouteError(ValueError):
    """The query could not be resolved to a supported request."""


def list_regions(districts: list[DistrictInfo]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for district in districts:
        result.setdefault(region_key(district.state), []).append(district.id)
        result[district.id] = [district.id]
    return result


def _name_sources(districts: list[DistrictInfo], aliases: dict[str, str]) -> dict[str, set[str]]:
    known: dict[str, set[str]] = {}
    for district in districts:
        state = region_key(district.state)
        for name, key in (
            (district.name, district.id),
            (district.id, district.id),
            (district.state, state),
        ):
            known.setdefault(name_key(name), set()).add(key)
    for name, target in aliases.items():
        known.setdefault(name_key(name), set()).add(target)
    return known


def _region(
    request: WeatherRequest,
    districts: list[DistrictInfo],
    aliases: dict[str, str],
) -> str:
    known = _name_sources(districts, aliases)
    if request.region:
        found = known.get(name_key(request.region), set())
    else:
        query = name_key(request.query)
        matches = [
            keys
            for word, keys in known.items()
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", query)
        ]
        found = set().union(*matches)
    # A district mention already implies its parent state.
    short = {key for key in found if not any(other.startswith(key + "/") for other in found)}
    if len(short) != 1:
        raise RouteError("Name one supported state or district.")
    return short.pop()


def parse_query(
    request: WeatherRequest,
    districts: list[DistrictInfo],
    aliases: dict[str, str],
    now: datetime,
    zone: ZoneInfo,
) -> Plan:
    region = _region(request, districts, aliases)
    issue = request.issue_date
    if issue is None and (matches := ISO.findall(request.query)):
        if len(set(matches)) != 1:
            raise RouteError("Supply one issue date.")
        try:
            issue = date.fromisoformat(matches[0])
        except ValueError as exc:
            raise RouteError("Use a valid issue date in YYYY-MM-DD format.") from exc
    latest = now.astimezone(zone).date() - timedelta(days=1)
    if issue is not None and issue > latest:
        raise RouteError("Use the date of a completed local weather day.")
    intent = request.intent
    if intent is None:
        query = name_key(request.query)
        if re.search(r"\b(advice|advisory|should|sow|plant|irrigate|recommend)\b", query):
            intent = Intent.ADVISORY
        elif re.search(r"\b(phase|onset|withdrawal|status|break)\b", query):
            intent = Intent.STATUS
        else:
            intent = Intent.FORECAST
    regions = list_regions(districts)
    if region not in regions:
        raise RouteError("This region has no prepared forecast data.")
    return Plan(
        region=region,
        districts=regions[region],
        issue_date=issue or latest,
        explicit_date=issue is not None,
        intent=intent,
    )
