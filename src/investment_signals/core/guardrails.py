"""Checks that run before a document reaches the model, and after it writes.

Two rules matter for this version:

- Retrieved text is untrusted. A document that tries to override the
  instructions is dropped and named in the brief, not quoted.
- Model prose must not contain digits. Tables rendered by code are the only
  place figures appear, so a draft that invents or copies a number is retried
  and then replaced.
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


def contains_digit(text: str) -> bool:
    """True when the text contains any decimal digit."""

    return re.search(r"\d", text) is not None


class HasProse(Protocol):
    """A draft the digit guardrail can read."""

    def prose(self) -> str:
        """Return every string the model wrote."""


async def accept_or_replace[DraftT: HasProse](
    produce: Callable[[str], Awaitable[DraftT]],
    fallback: DraftT,
) -> tuple[DraftT, str]:
    """Keep a draft with no digits, retry once, then use the fallback.

    The status is ``accepted``, ``accepted_on_retry``, or ``replaced``.
    """

    first = await produce("Do not include digits.")
    if not contains_digit(first.prose()):
        return first, "accepted"
    second = await produce(
        "Your previous draft contained a digit. Rewrite it with no digits at all."
    )
    if not contains_digit(second.prose()):
        return second, "accepted_on_retry"
    return fallback, "replaced"
