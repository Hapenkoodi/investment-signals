"""Look through funds and ETFs to country and sector exposure.

A stock counts entirely in its own sector and country. A fund or ETF is split
by its allocation when one is known. The price source is used when it has a
split. A split entered on the holding is used only when the source has none.
A missing split is not guessed: that holding stays in the ETF or Fund group,
and its country stays Unknown. Weights are fractions of the holding.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from investment_signals.plugins.investing.models import Holding, HoldingSnapshot

# Yahoo fund sector keys, and the names already used for stocks.
_SECTOR_NAMES = {
    "technology": "Technology",
    "financial_services": "Financials",
    "financials": "Financials",
    "consumer_defensive": "Consumer staples",
    "consumer_cyclical": "Consumer discretionary",
    "communication_services": "Communication services",
    "healthcare": "Healthcare",
    "industrials": "Industrials",
    "energy": "Energy",
    "utilities": "Utilities",
    "basic_materials": "Materials",
    "realestate": "Real estate",
    "real_estate": "Real estate",
}

# The sectors a portfolio can have a target for before it holds anything in them.
SECTORS = tuple(dict.fromkeys(_SECTOR_NAMES.values()))

_SUM_LOW = 0.98
_SUM_HIGH = 1.02


@dataclass(frozen=True)
class Allocation:
    """One fund's country and sector split. An empty map means that split is unknown."""

    sectors: tuple[tuple[str, float], ...]
    countries: tuple[tuple[str, float], ...]
    source: str
    as_of: date | None


@dataclass(frozen=True)
class Exposure:
    """Portfolio weights after funds with a known split have been opened."""

    sectors: tuple[tuple[str, float], ...]
    countries: tuple[tuple[str, float], ...]
    looked_through: tuple[str, ...]
    grouped: tuple[str, ...]


def sector_name(raw: str) -> str:
    """A readable sector name. An unknown key is kept, with underscores opened."""

    key = raw.strip()
    mapped = _SECTOR_NAMES.get(key.casefold().replace(" ", "_").replace("-", "_"))
    if mapped:
        return mapped
    return " ".join(key.replace("_", " ").split())


def parse_weights(
    raw: object, *, percent: bool = False, sectors: bool = True
) -> tuple[tuple[str, float], ...] | None:
    """Read a name-to-weight map. ``percent`` means the numbers are percents.

    The weights must add up to about 1, or about 100 when they are percents.
    A split outside that range is rejected rather than scaled into a guess.
    """

    if not isinstance(raw, dict) or not raw:
        return None
    parsed: list[tuple[str, float]] = []
    for name, value in raw.items():
        label = sector_name(str(name)) if sectors else " ".join(str(name).split())
        number = _number(value)
        if not label or number is None or number <= 0:
            return None
        parsed.append((label, number / 100.0 if percent else number))
    total = sum(weight for _name, weight in parsed)
    if total < _SUM_LOW or total > _SUM_HIGH:
        return None
    scaled = tuple((name, weight / total) for name, weight in parsed)
    return tuple(sorted(scaled, key=lambda item: (-item[1], item[0])))


def parse_weight_text(text: str, *, sectors: bool = True) -> tuple[tuple[str, float], ...] | None:
    """Read ``Technology: 40, Industrials: 60``. The numbers are percents."""

    cleaned = text.strip()
    if not cleaned:
        return None
    raw: dict[str, str] = {}
    for part in cleaned.split(","):
        if ":" not in part:
            return None
        name, value = part.split(":", 1)
        key = name.strip()
        if not key or key in raw:
            return None
        raw[key] = value.strip()
    return parse_weights(raw, percent=True, sectors=sectors)


def format_weight_text(weights: tuple[tuple[str, float], ...]) -> str:
    """Percents for the holding form, in the same order as stored."""

    return ", ".join(f"{name}: {weight * 100:.1f}" for name, weight in weights)


def allocation_from_maps(
    sectors: object,
    countries: object,
    *,
    source: str,
    as_of: date | None,
    percent: bool = False,
) -> Allocation | None:
    """Build an allocation when at least one split is usable."""

    sector_weights = parse_weights(sectors, percent=percent) or ()
    country_weights = parse_weights(countries, percent=percent, sectors=False) or ()
    if not sector_weights and not country_weights:
        return None
    return Allocation(sector_weights, country_weights, source, as_of)


def source_allocation(market: object, ticker: str) -> Allocation | None:
    reader = getattr(market, "allocation", None)
    if not callable(reader):
        return None
    found = reader(ticker)
    if isinstance(found, Allocation) and (found.sectors or found.countries):
        return found
    return None


def stock_country(market: object, ticker: str) -> str:
    reader = getattr(market, "country", None)
    if not callable(reader):
        return ""
    found = reader(ticker)
    return found.strip() if isinstance(found, str) else ""


def resolve_allocation(holding: Holding, market: object) -> Allocation | None:
    """Source split first, then the split entered on the holding."""

    sourced = source_allocation(market, holding.ticker)
    manual = _manual(holding)
    if sourced is None:
        return manual
    if manual is None:
        return sourced
    sectors = sourced.sectors or manual.sectors
    countries = sourced.countries or manual.countries
    source = sourced.source
    as_of = sourced.as_of
    if not sourced.sectors and manual.sectors:
        source = manual.source
        as_of = manual.as_of
    if not sourced.countries and manual.countries and sourced.sectors:
        source = f"{sourced.source}; countries manual"
    return Allocation(sectors, countries, source, as_of)


def portfolio_exposure(
    snapshots: list[HoldingSnapshot],
    holdings: list[Holding],
    sectors: dict[str, str],
    market: object,
) -> Exposure:
    """Country and sector weights of invested capital, funds opened when possible."""

    by_ticker = {holding.ticker: holding for holding in holdings}
    equity = sum(item.market_value_eur for item in snapshots)
    sector_totals: dict[str, float] = {}
    country_totals: dict[str, float] = {}
    looked: list[str] = []
    grouped: list[str] = []
    if equity <= 0:
        return Exposure((), (), (), ())
    for snapshot in snapshots:
        holding = by_ticker.get(snapshot.ticker)
        instrument = holding.instrument if holding is not None else "stock"
        allocation = resolve_allocation(holding, market) if holding is not None else None
        if instrument in {"etf", "fund"} and allocation is not None and allocation.sectors:
            looked.append(snapshot.ticker)
            _add(sector_totals, allocation.sectors, snapshot.market_value_eur)
        else:
            if instrument in {"etf", "fund"}:
                grouped.append(snapshot.ticker)
            label = sectors.get(snapshot.ticker, snapshot.sector or "Unknown")
            sector_totals[label] = sector_totals.get(label, 0.0) + snapshot.market_value_eur
        if instrument in {"etf", "fund"} and allocation is not None and allocation.countries:
            _add(country_totals, allocation.countries, snapshot.market_value_eur)
        elif instrument in {"etf", "fund"}:
            country_totals["Unknown"] = (
                country_totals.get("Unknown", 0.0) + snapshot.market_value_eur
            )
        else:
            country = stock_country(market, snapshot.ticker) or "Unknown"
            country_totals[country] = country_totals.get(country, 0.0) + snapshot.market_value_eur
    return Exposure(
        sectors=_ranked(sector_totals, equity),
        countries=_ranked(country_totals, equity),
        looked_through=tuple(looked),
        grouped=tuple(grouped),
    )


def _manual(holding: Holding) -> Allocation | None:
    if holding.allocation_date is None:
        return None
    sectors = holding.sector_weights or ()
    countries = holding.country_weights or ()
    if not sectors and not countries:
        return None
    return Allocation(sectors, countries, "Manual", holding.allocation_date)


def _add(
    totals: dict[str, float],
    weights: tuple[tuple[str, float], ...],
    value: float,
) -> None:
    for name, weight in weights:
        totals[name] = totals.get(name, 0.0) + value * weight


def _ranked(totals: dict[str, float], equity: float) -> tuple[tuple[str, float], ...]:
    ranked = [(name, value / equity) for name, value in totals.items()]
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return tuple(ranked)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", ".")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if number != number:
        return None
    return number
