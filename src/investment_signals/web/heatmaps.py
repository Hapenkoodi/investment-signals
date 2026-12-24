"""Heat tables: figures in cells whose colour repeats the sign and the size.

They are real tables, so the figures can be read without the colours.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from investment_signals.plugins.investing.monthly import MonthReturn
from investment_signals.plugins.investing.risk_shares import Pair

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MOST_HOLDINGS = 15
# A month of this size, up or down, has the full colour.
_FULL_MONTH = 0.08


@dataclass(frozen=True)
class HeatCell:
    """``heat`` is 0 to 100. A cell without a text has no data."""

    text: str = ""
    sign: str = ""  # "plus" or "minus"
    heat: int = 0


@dataclass(frozen=True)
class YearRow:
    year: int
    months: tuple[HeatCell, ...]
    total: str


@dataclass(frozen=True)
class CorrelationRow:
    name: str
    cells: tuple[HeatCell, ...]


@dataclass(frozen=True)
class CorrelationTable:
    columns: tuple[str, ...]
    rows: tuple[CorrelationRow, ...]
    shown: int
    all: int


def month_rows(months: Sequence[MonthReturn]) -> tuple[YearRow, ...]:
    """The newest year first. A star means that the time is shorter than a month or a year."""

    rows = []
    for year in sorted({item.year for item in months}, reverse=True):
        found = {item.month: item for item in months if item.year == year}
        growth = 1.0
        for item in found.values():
            growth *= 1.0 + item.value
        whole = len(found) == 12 and all(item.whole for item in found.values())
        rows.append(
            YearRow(
                year,
                tuple(_month(found.get(number)) for number in range(1, 13)),
                _signed((growth - 1.0) * 100, 1) + "%" + ("" if whole else "*"),
            )
        )
    return tuple(rows)


def correlation_table(
    names: Sequence[tuple[str, str]], pairs: Sequence[Pair]
) -> CorrelationTable | None:
    """``names`` are tickers and names, the largest holding first. None without two pairs."""

    values = {frozenset(pair.tickers): pair.correlation for pair in pairs}
    in_pairs = {ticker for pair in pairs for ticker in pair.tickers}
    known = [item for item in names if item[0] in in_pairs]
    shown = known[:MOST_HOLDINGS]
    if len(shown) < 3:
        return None
    rows = tuple(
        CorrelationRow(
            name,
            tuple(
                _cell(values[frozenset((ticker, other))], 1.0, 2)
                for other, _name in shown[: index + 1]
            ),
        )
        for index, (ticker, name) in enumerate(shown[1:])
    )
    return CorrelationTable(
        tuple(name for _ticker, name in shown[:-1]), rows, len(shown), len(known)
    )


def _month(item: MonthReturn | None) -> HeatCell:
    if item is None:
        return HeatCell()
    cell = _cell(item.value * 100, _FULL_MONTH * 100, 1)
    return cell if item.whole else HeatCell(cell.text + "*", cell.sign, cell.heat)


def _cell(value: float, full: float, decimals: int) -> HeatCell:
    shown = round(value, decimals)
    sign = "plus" if shown > 0 else "minus" if shown < 0 else ""
    return HeatCell(_signed(value, decimals), sign, round(min(1.0, abs(shown) / full) * 100))


def _signed(value: float, decimals: int) -> str:
    shown = round(value, decimals)
    sign = "+" if shown > 0 else "−" if shown < 0 else ""
    return f"{sign}{abs(shown):.{decimals}f}"
