"""Sources for the sentences a model writes.

Code makes the list of sources and gives each one an id. The model names the ids
that a paragraph rests on, and code checks them. A paragraph without a source
from the list is asked again once and then removed. The check proves that the
source exists and was given to the model. It does not prove that the source says
what the paragraph says. ``investment-signals evaluate`` measures that.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Container, Sequence
from dataclasses import dataclass
from typing import Protocol, Self

from pydantic import BaseModel, Field

from investment_signals.core.guardrails import contains_figure, figures

SOURCE_RULE = (
    "Give each paragraph the ids of the sources it rests on, copied from the list of sources. "
    "A paragraph without a source from the list is removed. "
    "Do not write an id or a list of sources in the text itself."
)


@dataclass(frozen=True)
class Source:
    """Something the reader can open. ``heading`` is its title in the finished document."""

    id: str
    title: str
    heading: str


class Claim(BaseModel):
    """One paragraph and the ids of its sources."""

    text: str
    sources: list[str] = Field(default_factory=list)


class SourcedDraft(Protocol):
    def prose(self) -> str: ...

    def claims(self) -> Sequence[Claim]: ...

    def with_claims(self, claims: list[Claim]) -> Self: ...


def letter_id(kind: str, index: int) -> str:
    """``document-a``, ``document-b``. Letters, because a model must not write figures."""

    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("a") + rest) + letters
    return f"{kind}-{letters}"


def source_lines(sources: Sequence[Source]) -> list[str]:
    """The list for a prompt."""

    return ["Sources, by id:", *(f"- {item.id}: {item.title}" for item in sources)]


def with_known_sources(claims: Sequence[Claim], known: Container[str]) -> list[Claim]:
    """The claims that have a known source, without the unknown ids and repeats."""

    kept = []
    for claim in claims:
        ids = [item.strip() for item in claim.sources]
        found = [item for item in dict.fromkeys(ids) if item in known]
        if found:
            kept.append(Claim(text=claim.text, sources=found))
    return kept


async def accept_sourced[DraftT: SourcedDraft](
    produce: Callable[[str], Awaitable[DraftT]],
    fallback: DraftT,
    known: Container[str],
) -> tuple[DraftT, str]:
    """Keep a draft without figures whose every claim has a source. Ask again once.

    The status is ``accepted``, ``accepted_on_retry``, ``trimmed`` when claims
    without a source were removed, or ``replaced`` when the fallback is used.
    """

    first = await produce("Do not include figures.")
    kept = with_known_sources(first.claims(), known)
    found = figures(first.prose())
    if not found and len(kept) == len(first.claims()):
        return first.with_claims(kept), "accepted"
    wrong = []
    if found:
        wrong.append(
            f"Your previous draft contained figures ({', '.join(found)}). "
            "Rewrite it without them. Names such as Q3 or 5G may stay."
        )
    if len(kept) < len(first.claims()):
        wrong.append(
            "Some paragraphs of your previous draft had no source from the list. "
            "Give each paragraph an id from the list, or leave the paragraph out."
        )
    second = await produce(" ".join(wrong))
    kept = with_known_sources(second.claims(), known)
    if contains_figure(second.prose()) or not kept:
        return fallback, "replaced"
    status = "accepted_on_retry" if len(kept) == len(second.claims()) else "trimmed"
    return second.with_claims(kept), status


def heading_anchor(heading: str) -> str:
    """The anchor GitHub gives a heading: ``us_growth.md`` is ``us_growthmd``."""

    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def markdown_line(claim: Claim, sources: dict[str, Source]) -> str:
    """``Sources: [Risk](#risk)``. Empty for text that code wrote."""

    links = [
        f"[{sources[item].title}](#{heading_anchor(sources[item].heading)})"
        for item in claim.sources
        if item in sources
    ]
    return "Sources: " + ", ".join(links) if links else ""
