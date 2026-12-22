"""Basic facts about a company, as the price source reports them.

The description is the source's own text. It is shown on a page and never
given to the model.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path
from urllib.parse import urlsplit

import yaml

SUMMARY_LENGTH = 900
LEAD_LENGTH = 180

# A full stop after one of these does not end a sentence.
_ABBREVIATIONS = frozenset(("co", "corp", "dr", "inc", "ltd", "mr", "ms", "no", "st", "vs"))


@dataclass(frozen=True)
class Profile:
    """An empty text or None is a fact the source did not have."""

    sector: str = ""
    industry: str = ""
    country: str = ""
    city: str = ""
    exchange: str = ""
    currency: str = ""
    employees: int | None = None
    market_cap: float | None = None
    dividend_yield: float | None = None
    website: str = ""
    summary: str = ""
    # The source also said what the company does. False for a profile saved before 0.7.6.
    complete: bool = False


def profile_from_info(info: Mapping[str, object]) -> Profile:
    """Map a yfinance ``info`` dict. Yahoo gives the dividend yield in percent."""

    percent = _number(info.get("dividendYield"))
    summary = shorten(info.get("longBusinessSummary"))
    return Profile(
        sector=_text(info.get("sector")),
        industry=_text(info.get("industry")),
        country=_text(info.get("country")),
        city=_text(info.get("city")),
        exchange=_text(info.get("fullExchangeName")),
        currency=_text(info.get("currency")).upper(),
        employees=_count(info.get("fullTimeEmployees")),
        market_cap=_number(info.get("marketCap")),
        dividend_yield=None if percent is None else percent / 100.0,
        website=web_address(info.get("website")),
        summary=summary,
        complete=bool(summary),
    )


def profile_from_row(row: Mapping[str, object]) -> Profile:
    """Read a profile this app saved, or one from the example file."""

    return Profile(
        sector=_text(row.get("sector")),
        industry=_text(row.get("industry")),
        country=_text(row.get("country")),
        city=_text(row.get("city")),
        exchange=_text(row.get("exchange")),
        currency=_text(row.get("currency")).upper(),
        employees=_count(row.get("employees")),
        market_cap=_number(row.get("market_cap")),
        dividend_yield=_number(row.get("dividend_yield")),
        website=web_address(row.get("website")),
        summary=shorten(row.get("summary")),
        complete=row.get("complete") is True,
    )


def merge_profiles(saved: Profile | None, found: Profile | None) -> Profile | None:
    """Fill the gaps of a saved profile. Saved facts stay, and the longer description wins."""

    if saved is None or found is None:
        return saved or found
    gaps = {
        field.name: getattr(found, field.name)
        for field in fields(Profile)
        if getattr(saved, field.name) in ("", None)
    }
    return replace(
        saved,
        **{
            **gaps,
            "summary": max(saved.summary, found.summary, key=len),
            "complete": saved.complete or found.complete,
        },
    )


def load_fixture_profiles(path: Path) -> dict[str, Profile]:
    """The fictional companies of the demo. A missing file is an empty result."""

    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    rows = raw.items() if isinstance(raw, dict) else ()
    return {str(key).upper(): profile_from_row(row) for key, row in rows if isinstance(row, dict)}


def web_address(value: object) -> str:
    """Only a plain web address may become a link."""

    text = _text(value)
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    return text if parts.scheme in {"http", "https"} and parts.hostname else ""


def shorten(value: object, limit: int = SUMMARY_LENGTH) -> str:
    """The first whole sentences that fit, or the first words when one is too long."""

    text = " ".join(value.split()) if isinstance(value, str) else ""
    if len(text) <= limit:
        return text
    end = max((end for end in _sentence_ends(text) if end <= limit), default=0)
    if end >= limit // 3:
        return text[:end]
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def lead(summary: str) -> str:
    """The first sentence of a description, which says what the company does."""

    return shorten(summary[: next(_sentence_ends(summary), len(summary))], LEAD_LENGTH)


def _sentence_ends(text: str) -> Iterator[int]:
    for match in re.finditer(r"(\S+)[.!?] (?![a-z])", text):
        word = match[1].lstrip("(").casefold()
        # A single letter or a word with a full stop inside is an initial, as in "U.S.".
        if len(word) > 1 and "." not in word and word not in _ABBREVIATIONS:
            yield match.end() - 1


def _text(value: object) -> str:
    return " ".join(value.split())[:200] if isinstance(value, str) else ""


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _count(value: object) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number > 0 else None
