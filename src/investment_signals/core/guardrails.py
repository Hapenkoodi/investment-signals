"""Checks that run before a document reaches the model, and after it writes.

Two rules matter for this version:

- Retrieved text is untrusted. A document that tries to override the
  instructions is dropped and named in the brief, not quoted.
- Model prose must not contain figures. Tables rendered by code are the only
  place figures appear, so a draft that invents or copies a number is retried
  and then replaced. A number that is part of a name is not a figure: Q3, H1,
  OMXH25, 5G, 4K, and the index names in ``NAMED_NUMBERS`` pass. Anything
  else with a digit, including a year, is treated as a figure.
"""

import re
from collections.abc import Awaitable, Callable
from typing import Protocol

_INJECTION = (
    re.compile(r"ignore (all |any |the )?(previous|above|prior) instructions", re.IGNORECASE),
    re.compile(r"disregard (the )?(rules|instructions|prompt)", re.IGNORECASE),
    re.compile(r"you are now", re.IGNORECASE),
    re.compile(r"system prompt", re.IGNORECASE),
)


def injection_phrase(text: str) -> str | None:
    """Return the matched override phrase, or None when the text is ordinary."""

    for pattern in _INJECTION:
        match = pattern.search(text)
        if match is not None:
            return match.group(0)
    return None


NAMED_NUMBERS = (
    "S&P 500",
    "Nasdaq-100",
    "Nasdaq 100",
    "Euro Stoxx 50",
    "Stoxx Europe 600",
    "Stoxx 600",
    "FTSE 100",
    "Russell 2000",
)

_NAME = "|".join(
    [
        *(re.escape(term) for term in NAMED_NUMBERS),
        # Letters then digits: Q3, H1, OMXH25, M365, A320.
        r"\b[A-Za-z]+\d+\b",
        # A digit with one letter that names a technology, not a multiplier.
        r"\b[3-6]G\b",
        r"\b3D\b",
        r"\b4K\b",
    ]
)
_TOKENS = re.compile(rf"(?P<name>{_NAME})|(?P<figure>\d+(?:[.,]\d+)*)", re.IGNORECASE)


def contains_digit(text: str) -> bool:
    """True when the text contains any decimal digit."""

    return re.search(r"\d", text) is not None


def figures(text: str) -> list[str]:
    """Return the numbers in the text that are not part of a name."""

    return [match.group("figure") for match in _TOKENS.finditer(text) if match.group("figure")]


def contains_figure(text: str) -> bool:
    """True when the text has a number that is not part of a name."""

    return bool(figures(text))


def strip_figures(text: str) -> str:
    """Blank out figures and keep names such as Q3 or 5G intact."""

    return _TOKENS.sub(lambda match: " " if match.group("figure") else match.group(0), text)


class HasProse(Protocol):
    """A draft the digit guardrail can read."""

    def prose(self) -> str:
        """Return every string the model wrote."""


async def accept_or_replace[DraftT: HasProse](
    produce: Callable[[str], Awaitable[DraftT]],
    fallback: DraftT,
) -> tuple[DraftT, str]:
    """Keep a draft with no figures, retry once, then use the fallback.

    The status is ``accepted``, ``accepted_on_retry``, or ``replaced``.
    """

    first = await produce("Do not include figures.")
    found = figures(first.prose())
    if not found:
        return first, "accepted"
    second = await produce(
        f"Your previous draft contained figures ({', '.join(found)}). "
        "Rewrite it without them. Names such as Q3 or 5G may stay."
    )
    if not contains_figure(second.prose()):
        return second, "accepted_on_retry"
    return fallback, "replaced"
