"""Rows for the watchlist page. Prices come from the market adapter."""

from dataclasses import dataclass

from markupsafe import Markup

from investment_signals.plugins.investing.market import build_market
from investment_signals.plugins.investing.watchlist import (
    WatchlistError,
    WatchSnapshot,
    load_watchlist,
    quote_watchlist,
)
from investment_signals.web.format import percent
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import dashboard_market


@dataclass(frozen=True)
class WatchRow:
    ticker: str
    name: str
    note: str
    price: str
    day_change: str
    day_class: str
    period_change: str
    period_class: str
    target: str
    versus_target: str
    versus_class: str
    sector: str
    pe: str
    dividend: str
    market_cap: str
    spark: Markup
    error: str


def load_watch_rows(paths: WebPaths) -> tuple[list[WatchRow], str]:
    """Quote the private watchlist. A bad file returns the message and no rows."""

    try:
        items = load_watchlist(paths.watchlist_path)
    except WatchlistError as exc:
        return [], str(exc)
    market = build_market(dashboard_market(paths), paths.market_dir)
    return [_row(item) for item in quote_watchlist(items, market)], ""


def _row(item: WatchSnapshot) -> WatchRow:
    rising = item.period_change is not None and item.period_change >= 0
    return WatchRow(
        ticker=item.ticker,
        name=item.name,
        note=item.note,
        price="—" if item.price is None else f"{item.price:,.2f} {item.currency}",
        day_change="—" if item.day_change is None else percent(item.day_change, signed=True),
        day_class=_tone(item.day_change),
        period_change=(
            "—" if item.period_change is None else percent(item.period_change, signed=True)
        ),
        period_class=_tone(item.period_change),
        target="—" if item.target_price is None else f"{item.target_price:,.2f}",
        versus_target=(
            "—" if item.versus_target is None else percent(item.versus_target, signed=True)
        ),
        versus_class=_tone(item.versus_target),
        sector=item.sector,
        pe="" if item.trailing_pe is None else f"{item.trailing_pe:.1f}",
        dividend="" if item.dividend_yield is None else percent(item.dividend_yield),
        market_cap="" if item.market_cap is None else f"{item.market_cap:,.0f} {item.currency}",
        spark=_spark(item.closes, rising),
        error=item.error,
    )


def _tone(value: float | None) -> str:
    if value is None or value == 0:
        return "flat"
    return "up" if value > 0 else "down"


def _spark(closes: tuple[float, ...], rising: bool) -> Markup:
    if len(closes) < 2:
        return Markup("")
    width, height = 120, 36
    low, high = min(closes), max(closes)
    span = high - low or 1.0
    coords: list[str] = []
    for index, value in enumerate(closes):
        x = index / (len(closes) - 1) * (width - 4) + 2
        y = height - 4 - (value - low) / span * (height - 8)
        coords.append(f"{x:.1f},{y:.1f}")
    stroke = "var(--gain)" if rising else "var(--loss)"
    points = " ".join(coords)
    return Markup(
        f'<svg class="spark" viewBox="0 0 {width} {height}" role="img" aria-label="Price path">'
        f'<polyline fill="none" stroke="{stroke}" stroke-width="1.5" '
        f'stroke-linejoin="round" stroke-linecap="round" points="{points}"/>'
        "</svg>"
    )
