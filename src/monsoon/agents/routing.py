"""Resolve a structured request or a small English weather query without an LLM."""

import re
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

from monsoon.agents.state import DistrictInfo, Intent, Plan, WeatherRequest
from monsoon.data.aggregation import name_key
from monsoon.prediction.data import region_key

ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
GREETING = re.compile(r"(?:hi|hello|hey|good morning|good evening|help)(?: there)?")
GUIDANCE = re.compile(
    r"\b(advice|advisory|guidance|should|sow|sowing|plant|irrigat\w*|recommend\w*|"
    r"precaution\w*|protect\w*|prepar\w*|drainage|crop\w*|farm\w*|reservoir|safety|"
    r"harvest\w*|spray\w*|fertili[sz]\w*|maize|paddy|ragi|rice|coffee|coconut|rubber|pepper)\b"
)
WEATHER_TOPIC = re.compile(
    r"\b(weather|rain\w*|forecast|monsoon|today|tomorrow|week|temperature|phase|"
    r"flood\w*|drain\w*|safety|water|guidance)\b"
)


def _can_use_context(query: str) -> bool:
    if not (WEATHER_TOPIC.search(query) or GUIDANCE.search(query)):
        return False
    qualifiers = {
        "a",
        "an",
        "any",
        "at",
        "current",
        "daily",
        "dry",
        "heavy",
        "latest",
        "light",
        "local",
        "me",
        "moderate",
        "my",
        "next",
        "our",
        "the",
        "this",
        "wet",
        "weekly",
    }
    # An unfamiliar name after a location cue or in "City weather" needs clarification.
    candidates = re.findall(
        r"\b(?:in|near|around|at|from|for|what about|how about) ([a-z]+)", query
    )
    if first := re.match(r"^([a-z]+) (?:weather|forecast)\b", query):
        candidates.append(first[1])
    return all(
        word in qualifiers or WEATHER_TOPIC.fullmatch(word) or GUIDANCE.fullmatch(word)
        for word in candidates
    )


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
        if GREETING.fullmatch(query):
            raise RouteError(
                "Hello! Ask about a rainfall forecast, the monsoon phase, or guidance for "
                "farms, floods and reservoirs. You can name a district or use the chat location."
            )
        # Correct only a close, unambiguous spelling of a place name.
        vocabulary = {word for name in known for word in name.split() if len(word) >= 5}
        words = query.split()
        for index, word in enumerate(words):
            if len(word) < 5 or word in vocabulary:
                continue
            ranked = sorted(
                (SequenceMatcher(None, word, name).ratio(), name)
                for name in vocabulary
                if name[:2] == word[:2] and abs(len(name) - len(word)) <= 2
            )
            if (
                ranked
                and ranked[-1][0] >= 0.84
                and (len(ranked) == 1 or ranked[-1][0] - ranked[-2][0] >= 0.05)
            ):
                words[index] = ranked[-1][1]
        query = " ".join(words)
        # Bengaluru Rural and Bangalore Rural take precedence over their city aliases.
        spans = [
            (m.start(), m.end(), keys)
            for word, keys in known.items()
            for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", query)
        ]
        found = set().union(
            *(
                keys
                for start, end, keys in spans
                if not any(a <= start and end <= b and b - a > end - start for a, b, _ in spans)
            )
        )
        if not found and request.context_region and _can_use_context(query):
            found = known.get(name_key(request.context_region), set())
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
        if GUIDANCE.search(query):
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
