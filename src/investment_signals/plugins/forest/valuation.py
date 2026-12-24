"""Every figure of a listing, and what is worth a look. No model is used here."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from investment_signals.plugins.forest.listings import Listing
from investment_signals.plugins.forest.statistics import Benchmark, Statistics, find_benchmark

# An asking price this far from the median of past sales is pointed out.
FAR = Decimal("0.20")
LIMIT, CHEAP, DROP = "limit", "cheap", "drop"


@dataclass(frozen=True)
class Notice:
    kind: str
    # Changes when there is something new to tell, so one thing is told once.
    key: str
    text: str


@dataclass(frozen=True)
class Valuation:
    listing: Listing
    per_ha: Decimal
    per_m3: Decimal | None
    timber_per_ha: Decimal | None
    benchmark: Benchmark | None
    versus_median: Decimal | None  # 0.10 is ten percent above.
    price_change: Decimal | None  # Since the price before this one.
    notices: tuple[Notice, ...]


def value(listing: Listing, book: Statistics | None) -> Valuation:
    price = listing.price_eur
    per_ha = price / listing.area_ha
    benchmark = find_benchmark(book, listing.municipality, listing.area_ha) if book else None
    versus = per_ha / benchmark.median_per_ha - 1 if benchmark else None
    change = price / listing.prices[-2].eur - 1 if len(listing.prices) > 1 else None
    notices = []
    if listing.limit_per_ha is not None and per_ha <= listing.limit_per_ha:
        notices.append(
            Notice(
                LIMIT,
                f"{listing.id}:{LIMIT}:{listing.limit_per_ha}",
                "The asking price per hectare is at or below your limit.",
            )
        )
    if versus is not None and versus <= -FAR and benchmark is not None:
        notices.append(
            Notice(
                CHEAP,
                f"{listing.id}:{CHEAP}",
                "The asking price per hectare is far below the median of past sales. "
                "Check why: young stands, felled areas, and peatland cost less.",
            )
        )
    if change is not None and change < 0:
        notices.append(
            Notice(
                DROP,
                f"{listing.id}:{DROP}:{listing.prices[-1].day}:{price}",
                "The asking price has come down.",
            )
        )
    timber = listing.timber_m3
    return Valuation(
        listing=listing,
        per_ha=per_ha,
        per_m3=price / timber if timber else None,
        timber_per_ha=timber / listing.area_ha if timber else None,
        benchmark=benchmark,
        versus_median=versus,
        price_change=change,
        notices=tuple(notices),
    )


def situation(item: Valuation) -> list[str]:
    """The same in words, for the model. A model that sees no figures cannot repeat one."""

    if item.versus_median is None:
        words = ["There are no past sales to compare the asking price with."]
    else:
        level = (
            "far below"
            if item.versus_median <= -FAR
            else "far above"
            if item.versus_median >= FAR
            else "near"
        )
        words = [f"The asking price per hectare is {level} the median of past sales nearby."]
    if item.per_m3 is None:
        words.append("The volume of timber is not known.")
    if item.price_change is not None:
        words.append(f"The asking price has {'come down' if item.price_change < 0 else 'gone up'}.")
    if any(notice.kind == LIMIT for notice in item.notices):
        words.append("The asking price per hectare is at or below the reader's own limit.")
    return words
