"""The sources and prompts of the commentary agents.

The brief and the model evaluation both use these, so the evaluation measures
what the brief does.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from investment_signals.core.citations import Source, letter_id, source_lines
from investment_signals.core.guardrails import strip_figures

HOLDINGS = Source("holdings", "Holdings", "Holdings")
PERFORMANCE = Source("performance", "Performance", "Performance")
FUNDAMENTALS = Source("fundamentals", "Fundamentals", "Fundamentals")
RISK = Source("risk", "Risk", "Risk")
ALERTS = Source("alerts", "Alerts", "Alerts")
TAX = Source("tax", "Tax", "Tax")
NEWS = Source("news", "News", "News")
WATCHLIST = Source("watchlist", "Watchlist", "Watchlist")

DATA_SOURCES = (HOLDINGS, PERFORMANCE, FUNDAMENTALS, RISK)
RISK_SOURCES = (RISK, ALERTS, HOLDINGS)
TAX_SOURCES = (TAX, HOLDINGS)
SUMMARY_SOURCES = (ALERTS, HOLDINGS, PERFORMANCE, RISK, TAX, NEWS)

_TASK = "Write a headline and two short paragraphs."
_RELEASES = "Calendar and releases"


def document_sources(names: Sequence[str], companies: Sequence[str]) -> tuple[Source, ...]:
    """One source per document and per release, in the order they are given."""

    documents = [
        Source(letter_id("document", index), _plain(name), name)
        for index, name in enumerate(dict.fromkeys(names))
    ]
    releases = [
        Source(letter_id("release", index), f"Release of {_plain(company)}", _RELEASES)
        for index, company in enumerate(companies)
    ]
    return (*documents, *releases)


def situation_prompt(notes: Sequence[str], sources: Sequence[Source], extra: str = "") -> str:
    """For the data, risk, and tax notes. ``notes`` are written by code, without figures."""

    lines = ["Situation:", *notes]
    if extra:
        lines.append(extra)
    return "\n".join([*lines, *source_lines(sources), _TASK])


def news_prompt(
    excerpts: Sequence[tuple[str, str]], releases: Sequence[tuple[str, str]]
) -> tuple[str, tuple[Source, ...]]:
    """``excerpts`` are file names and texts, and ``releases`` are companies and texts."""

    if not excerpts and not releases:
        prompt = "DOCUMENT_STATE: empty\nNo source documents were indexed."
        return "\n".join([prompt, *source_lines((NEWS,))]), (NEWS,)
    sources = document_sources([name for name, _ in excerpts], [name for name, _ in releases])
    ids = {item.heading: item.id for item in sources if item.heading != _RELEASES}
    lines = ["DOCUMENT_STATE: ready", "Sources, by id:"]
    for name, text in excerpts:
        lines.append(f"- {ids[name]}: {name}: {strip_figures(text)}")
    for source, (_company, text) in zip(
        (item for item in sources if item.heading == _RELEASES), releases, strict=True
    ):
        lines.append(f"- {source.id}: {source.title}: {strip_figures(text)}")
    lines.append("Write a headline and two short paragraphs about the background only.")
    return "\n".join(lines), sources


def summary_prompt(headlines: Sequence[str], alerts: str, notes: Sequence[str]) -> str:
    return "\n".join(
        [
            "Agent headlines:",
            *(f"- {item}" for item in headlines if item),
            f"Alert codes: {alerts}",
            *notes,
            *source_lines(SUMMARY_SOURCES),
            "Write a headline, a short summary, and a reading order.",
        ]
    )


def _plain(text: str) -> str:
    """A title from a file or a feed, without anything that would end a link."""

    return re.sub(r"[\[\]()<>\n]", " ", text).strip()
