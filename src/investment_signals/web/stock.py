"""Per-stock indicator page. Every figure comes from code."""

from dataclasses import dataclass
from datetime import date

from investment_signals.plugins.investing.indicators import (
    Indicator,
    StatementFacts,
    financial_indicators,
    risk_indicators,
)
from investment_signals.plugins.investing.manual_prices import (
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError, build_market
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError, euro_value_series
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.web.format import instrument_label, percent
from investment_signals.web.paths import WebPaths
from investment_signals.web.snapshot import dashboard_market

_OWN_LABEL = "Other holdings"
_OWN_DETAIL = (
    "OLS beta of daily returns on the other holdings' euro value. Sample covariance, common dates."
)
_WHOLE_LABEL = "Portfolio"
_WHOLE_DETAIL = (
    "OLS beta of daily returns on the portfolio euro value. Sample covariance, common dates."
)
_NO_BENCHMARK = "No benchmark"


@dataclass(frozen=True)
class IndicatorRow:
    label: str
    value: str
    source: str
    as_of: str
    tone: str
    detail: str


@dataclass(frozen=True)
class StockView:
    ticker: str
    name: str
    instrument: str
    financial: tuple[IndicatorRow, ...]
    risk: tuple[IndicatorRow, ...]
    note: str


def load_stock(paths: WebPaths, ticker: str, *, today: date | None = None) -> StockView | None:
    """Build the indicator page for a holding or a watchlist name. Unknown tickers return None."""

    key = ticker.strip().upper()
    if not key:
        return None
    portfolio = _portfolio(paths)
    holding = None
    if portfolio is not None:
        holding = next((item for item in portfolio.holdings if item.ticker.upper() == key), None)
    if holding is None and not _on_watchlist(paths, key):
        return None
    market = build_market(dashboard_market(paths), paths.market_dir, today)
    facts = _statement(market, key, today or date.today())
    if holding is not None:
        name = holding.name or key
        instrument = instrument_label(holding.instrument)
    else:
        name = market.fundamentals(key).name or key
        instrument = "Watchlist"
    closes: list[tuple[date, float]] = []
    note = ""
    try:
        closes = [(bar.date, bar.close) for bar in market.history(key)]
    except MarketDataError:
        if holding is not None and holding.price_eur is not None:
            note = (
                "This name has a manual euro price and no close series, "
                "so the risk figures are blank."
            )
        else:
            note = (
                "This name has no price history in the current market source, "
                "so the risk figures are blank."
            )
    benchmark, bench_source, bench_detail = _benchmark(paths, market, portfolio, key)
    return StockView(
        ticker=key,
        name=name,
        instrument=instrument,
        financial=tuple(_row(item) for item in financial_indicators(facts)),
        risk=tuple(
            _row(item)
            for item in risk_indicators(
                closes,
                benchmark,
                benchmark_source=bench_source,
                benchmark_detail=bench_detail,
            )
        ),
        note=note,
    )


def _statement(market: MarketData, ticker: str, retrieved: date) -> StatementFacts:
    reader = getattr(market, "statement", None)
    if not callable(reader):
        return StatementFacts(None, None, None, None, None, market.source, None)
    result = reader(ticker, retrieved=retrieved)
    if not isinstance(result, StatementFacts):
        raise TypeError("statement() returned an unexpected value")
    return result


def _benchmark(
    paths: WebPaths,
    market: MarketData,
    portfolio: Portfolio | None,
    ticker: str,
) -> tuple[list[tuple[date, float]] | None, str, str]:
    """Beta uses the other holdings when this name is owned, otherwise the whole book."""

    if portfolio is None:
        return None, _NO_BENCHMARK, "No portfolio file, so beta is blank."
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    try:
        priced, prices, fx, _sectors, marks, mark_as_of, _skipped = mark_portfolio(
            portfolio, market, book
        )
    except (MarketDataError, PortfolioError, RiskError, OSError, ValueError):
        return None, _NO_BENCHMARK, "The portfolio could not be marked, so beta is blank."
    owned = any(item.ticker.upper() == ticker for item in portfolio.holdings)
    universe: list[Holding]
    if owned:
        universe = [item for item in priced if item.ticker.upper() != ticker]
        source, detail = _OWN_LABEL, _OWN_DETAIL
    else:
        universe = list(priced)
        source, detail = _WHOLE_LABEL, _WHOLE_DETAIL
    if not universe:
        return (
            None,
            _NO_BENCHMARK,
            "No other priced holding to use as a benchmark, so beta is blank.",
        )
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=universe,
    )
    try:
        series = euro_value_series(covered, prices, fx, euro_marks=marks, mark_as_of=mark_as_of)
    except (MarketDataError, RiskError, ValueError):
        return None, _NO_BENCHMARK, "The benchmark series could not be built, so beta is blank."
    if len(series) < 3:
        return None, _NO_BENCHMARK, "The benchmark series is too short, so beta is blank."
    return series, source, detail


def _portfolio(paths: WebPaths) -> Portfolio | None:
    from investment_signals.web.snapshot import view_portfolio

    try:
        return view_portfolio(paths)
    except PortfolioError:
        return None


def _on_watchlist(paths: WebPaths, ticker: str) -> bool:
    try:
        items = load_watchlist(paths.watchlist_path)
    except WatchlistError:
        return False
    return any(item.ticker.upper() == ticker for item in items)


def _row(item: Indicator) -> IndicatorRow:
    if item.value is None:
        shown = "—"
        tone = ""
    elif item.unit == "multiple":
        shown = f"{item.value:.2f}×"
        tone = ""
    elif item.unit == "ratio":
        shown = f"{item.value:.2f}"
        tone = ""
    else:
        shown = percent(item.value)
        tone = "down" if item.value < 0 else ""
    when = item.as_of.isoformat() if item.as_of else "—"
    return IndicatorRow(item.label, shown, item.source, when, tone, item.detail)
