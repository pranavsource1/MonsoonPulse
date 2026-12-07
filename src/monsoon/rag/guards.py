"""Check all narrative numbers and the provenance of every recommendation."""

import math
import re
import unicodedata
from datetime import date, datetime

from monsoon.rag.contracts import Draft, Fact, Recommendation, RetrievedChunk

MONTHS = r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
MONTHS += r"Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
DATES = re.compile(
    rf"\b(?:[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}|[0-9]{{1,2}} (?:{MONTHS}) [0-9]{{4}}"
    rf"|(?:{MONTHS}) [0-9]{{1,2}},? [0-9]{{4}})\b",
    re.IGNORECASE,
)
NUMBER = r"[-+]?(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?|"
NUMBER += r"\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
VALUES = re.compile(
    rf"(?P<low>{NUMBER})(?:\s*(?:–|—|-|\bto\b)\s*(?P<high>{NUMBER}))?"
    r"\s*(?P<unit>%|(?:mm|cm|m)(?:\s*(?:/|per\s+)\s*day)?\b|"
    r"percent\b|probability\b|days?\b|hours?\b|h\b)?",
    re.IGNORECASE,
)
NUMBER_WORDS = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|"
    r"forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|"
    r"billions?|lakhs?|crores?|dozens?|half|quarter|first|second|third|fourth|"
    r"fifth|sixth|seventh|eighth|ninth|tenth)\b",
    re.IGNORECASE,
)


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    for pattern in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(value.replace(",", ""), pattern).date()
        except ValueError:
            continue
    return None


def _quantity(amount: str, unit: str) -> tuple[str, float]:
    value = float(amount.replace(",", ""))
    unit = unit.casefold().split("/")[0].split(" per ")[0].strip()
    if unit in {"mm", "cm", "m"}:
        return "mm", value * {"mm": 1, "cm": 10, "m": 1000}[unit]
    if unit in {"%", "percent", "probability"}:
        return "probability", value if unit == "probability" else value / 100
    if unit in {"day", "days", "hour", "hours", "h"}:
        return "hours", value * (24 if unit in {"day", "days"} else 1)
    return "", value


def numeric_claim_checks(text: str, facts: list[Fact], valid_dates: list[date]) -> list[bool]:
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    text = " ".join(text.split())
    facts_by_unit: dict[str, list[float]] = {}
    dates = set(valid_dates)
    for fact in facts:
        if fact.valid_date is not None:
            dates.add(fact.valid_date)
        if fact.unit == "date" and isinstance(fact.value, str):
            if parsed := _date(fact.value):
                dates.add(parsed)
        if isinstance(fact.value, int | float):
            unit, value = _quantity(str(fact.value), fact.unit)
            if unit:
                facts_by_unit.setdefault(unit, []).append(value)

    checked = [_date(match[0]) in dates for match in DATES.finditer(text)]
    text = DATES.sub(" ", text)
    for match in VALUES.finditer(text):
        for token in (match["low"], match["high"]):
            if token is None:
                continue
            unit, value = _quantity(token, match["unit"] or "")
            tolerance = {"mm": 0.050001, "probability": 0.000501, "hours": 0.000001}.get(unit, 0)
            checked.append(
                bool(unit)
                and math.isfinite(value)
                and any(
                    math.isclose(value, known, rel_tol=0, abs_tol=tolerance)
                    for known in facts_by_unit.get(unit, [])
                )
            )
    residue = VALUES.sub(" ", text)
    checked.extend(False for _ in NUMBER_WORDS.finditer(residue))
    checked.extend(False for char in residue if char.isnumeric())
    return checked


def numbers_grounded(text: str, facts: list[Fact], valid_dates: list[date]) -> bool:
    return all(numeric_claim_checks(text, facts, valid_dates))


def citation_grounded(recommendation: Recommendation, matches: list[RetrievedChunk]) -> bool:
    eligible = {
        match.chunk.citation.chunk_id: match.chunk.text for match in matches if match.chunk.guidance
    }
    return (
        bool(recommendation.citations)
        and len(recommendation.citations) == len(set(recommendation.citations))
        and all(
            eligible.get(chunk_id) == recommendation.text for chunk_id in recommendation.citations
        )
    )


def check_draft(
    draft: Draft,
    facts: list[Fact],
    dates: list[date],
    matches: list[RetrievedChunk],
    headlines: set[str],
    rationales: set[str],
    limit: int,
) -> str | None:
    texts = [draft.headline]
    for item in draft.recommendations:
        texts.extend([item.text, item.rationale])
    if not all(numbers_grounded(text, facts, dates) for text in texts):
        return "number_not_grounded"
    if any(not citation_grounded(item, matches) for item in draft.recommendations):
        return "citation_not_grounded"
    if len(draft.recommendations) > limit or len(
        {item.text for item in draft.recommendations}
    ) != len(draft.recommendations):
        return "invalid_recommendation_selection"
    if draft.headline not in headlines or any(
        item.rationale not in rationales for item in draft.recommendations
    ):
        return "unapproved_wording"
    return None
