"""Which holdings have a price, and where it comes from. No network call."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from fi_tax.errors import TaxInputError
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import (
    MarketData,
    MarketDataError,
    looks_like_isin,
)
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.positions import positions, read_trades
from investment_signals.web.format import money
from investment_signals.web.paths import WebPaths
from investment_signals.web.pricing import CURRENCIES, PriceEntry
from investment_signals.web.snapshot import dashboard_market, open_market, view_portfolio

# A fund publishes a value on most banking days, so a month-old one was forgotten.
MAX_PRICE_AGE_DAYS = 31


@dataclass(frozen=True)
class PriceRow:
    """One holding, or one open position that only the trades know."""

    key: str
    name: str
    isin: str
    units: str
    cost: str
    source: str  # "exchange", "manual", or "" when there is no price
    price: str
    day: str
    note: str
    in_file: bool
    # What the forms show: the saved value, or what was typed before an error.
    price_text: str
    day_text: str
    ticker_text: str
    currency: str
    name_text: str
    ask_combine: bool


@dataclass(frozen=True)
class PricesPage:
    needed: tuple[PriceRow, ...]
    manual: tuple[PriceRow, ...]
    exchange: tuple[PriceRow, ...]
    tickers: tuple[str, ...]
    currencies: tuple[str, ...]
    last_day: str
    error: str = ""


def load_prices_page(
    paths: WebPaths,
    *,
    today: date | None = None,
    entries: Sequence[PriceEntry] = (),
    link: Mapping[str, str] | None = None,
    ask_combine: bool = False,
) -> PricesPage:
    """Sort every holding by where its price comes from.

    ``entries`` and ``link`` are a refused form, shown again as it was typed.
    """

    now = today or date.today()
    try:
        filed = load_portfolio(paths.portfolio_path)
        shown = view_portfolio(paths)
    except PortfolioError as exc:
        return PricesPage((), (), (), (), CURRENCIES, now.isoformat(), error=str(exc))
    market = open_market(paths)
    live = dashboard_market(paths) == "yfinance"
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    typed = {item.key.strip().upper(): item for item in entries}
    linked = link or {}
    counted = {item.ticker for item in shown.holdings}
    in_file = {item.ticker for item in filed.holdings}
    by_isin = {item.isin.strip().upper(): item.ticker for item in filed.holdings if item.isin}

    needed: list[PriceRow] = []
    manual: list[PriceRow] = []
    exchange: list[PriceRow] = []
    for holding in [*shown.holdings, *_only_in_trades(paths, shown)]:
        key = holding.ticker
        known = key in in_file
        isin = holding.isin or (key if looks_like_isin(key) else "")
        mark = euro_mark(holding, book)
        close = _last_close(market, key)
        source, price, day, note = "", "", "", ""
        if close is not None:
            source, day = "exchange", close[0].isoformat()
            price = money(close[1], code=holding.currency)
            note = _currency_note(market, holding)
        elif mark is not None:
            source, day = "manual", mark[0].isoformat()
            price = money(mark[1])
            if now - mark[0] > timedelta(days=MAX_PRICE_AGE_DAYS):
                note = f"The manual price is more than {MAX_PRICE_AGE_DAYS} days old."
        elif looks_like_isin(key):
            note = "Only an ISIN is known, and an ISIN is not sent to Yahoo."
        elif live:
            note = "No saved price yet. If it stays here after a refresh, check the ticker."
        else:
            note = "The example prices do not include this ticker."
        if key not in counted:
            note = f"In your trades, but not in your holdings. {note}".strip()
        entry = typed.get(key)
        mine = linked if linked.get("key", "").strip().upper() == key else {}
        row = PriceRow(
            key=key,
            name=holding.name if holding.name != key else "",
            isin=isin if isin != key else "",
            units=f"{holding.shares:,.4f}".rstrip("0").rstrip("."),
            cost=money(holding.cost_basis_eur),
            source=source,
            price=price,
            day=day,
            note=note,
            in_file=known,
            price_text=entry.price if entry else repr(mark[1]) if mark else "",
            day_text=entry.day if entry else mark[0].isoformat() if mark else "",
            ticker_text=mine.get("ticker") or ("" if known else by_isin.get(isin, "")),
            currency=mine.get("currency") or holding.currency,
            name_text=mine.get("name", ""),
            ask_combine=bool(mine) and ask_combine,
        )
        if source == "exchange":
            exchange.append(row)
        elif source == "manual" and not note:
            manual.append(row)
        else:
            needed.append(row)
    return PricesPage(
        needed=tuple(needed),
        manual=tuple(manual),
        exchange=tuple(exchange),
        tickers=tuple(
            sorted(item.ticker for item in filed.holdings if not looks_like_isin(item.ticker))
        ),
        currencies=CURRENCIES,
        last_day=now.isoformat(),
    )


def _only_in_trades(paths: WebPaths, shown: Portfolio) -> list[Holding]:
    """Open positions under an ISIN that the portfolio does not show."""

    try:
        found = positions(read_trades(paths.transactions_path))
    except TaxInputError:
        return []
    seen = {item.ticker for item in shown.holdings}
    return [
        Holding(
            ticker=key,
            name=key,
            shares=float(item.shares),
            currency="EUR",
            cost_basis_eur=float(item.cost_eur),
            account="arvo-osuustili",
            instrument=item.instrument,
        )
        for key, item in found.items()
        if key not in seen and looks_like_isin(key)
    ]


def _last_close(market: MarketData, ticker: str) -> tuple[date, float] | None:
    if looks_like_isin(ticker):
        return None
    try:
        bars = market.history(ticker)
    except MarketDataError:
        return None
    return (bars[-1].date, bars[-1].close) if bars else None


def _currency_note(market: MarketData, holding: Holding) -> str:
    """A price in one currency read as another puts a wrong value in the totals."""

    try:
        quoted = market.fundamentals(holding.ticker).currency.strip()
    except MarketDataError:
        quoted = ""
    if quoted and quoted != holding.currency:
        return f"The price source quotes this in {quoted}, but the holding says {holding.currency}."
    if holding.currency == "EUR":
        return ""
    try:
        rates = market.fx(holding.currency)
    except MarketDataError:
        rates = []
    return "" if rates else f"No euro rate for {holding.currency} is saved yet."
