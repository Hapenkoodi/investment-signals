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
from investment_signals.plugins.investing.market import (
    MarketData,
    MarketDataError,
    looks_like_isin,
)
from investment_signals.plugins.investing.models import Bar, Holding, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.positions import read_trades, traded_tickers
from investment_signals.plugins.investing.profile import Profile, merge_profiles
from investment_signals.plugins.investing.risk import RiskError, euro_value_series
from investment_signals.plugins.investing.suggestions import SuggestionError, load_days
from investment_signals.plugins.investing.trends import (
    STATE_DETAIL,
    price_trend,
    trend_indicators,
)
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.web.calendar_page import CompanyNews, company_news
from investment_signals.web.company import CompanyCard, company_card
from investment_signals.web.format import instrument_label, percent
from investment_signals.web.paths import WebPaths, suggestions_path
from investment_signals.web.snapshot import dashboard_market, open_market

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
    trend: tuple[IndicatorRow, ...]
    trend_state: str
    trend_detail: str
    trend_changes: tuple[str, ...]
    note: str
    company: CompanyCard
    news: CompanyNews


def load_stock(paths: WebPaths, ticker: str, *, today: date | None = None) -> StockView | None:
    """The page of a holding, a watchlist name, or a name in the trades. Others return None."""

    key = ticker.strip().upper()
    if not key:
        return None
    portfolio = _portfolio(paths)
    holding = None
    if portfolio is not None:
        holding = next((item for item in portfolio.holdings if item.ticker.upper() == key), None)
    followed = key in _watched(paths)
    if holding is None and not followed and key not in _traded(paths):
        return None
    market = open_market(paths)
    facts = _statement(market, key, today or date.today())
    if holding is not None:
        name = holding.name or key
        instrument = instrument_label(holding.instrument)
    else:
        name = market.fundamentals(key).name or key
        instrument = "Watchlist" if followed else "In your trades"
    bars: list[Bar] = []
    note = ""
    try:
        bars = market.history(key)
    except MarketDataError:
        if holding is not None and holding.price_eur is not None:
            note = (
                "This name has a manual euro price and no close series, "
                "so the trend and risk figures are blank."
            )
        else:
            note = (
                "This name has no price history in the current market source, "
                "so the trend and risk figures are blank."
            )
    benchmark, bench_source, bench_detail = _benchmark(paths, market, portfolio, key)
    trend = price_trend(bars)
    return StockView(
        ticker=key,
        name=name,
        instrument=instrument,
        financial=tuple(indicator_row(item) for item in financial_indicators(facts)),
        risk=tuple(
            indicator_row(item)
            for item in risk_indicators(
                [(bar.date, bar.close) for bar in bars],
                benchmark,
                benchmark_source=bench_source,
                benchmark_detail=bench_detail,
            )
        ),
        trend=tuple(indicator_row(item) for item in trend_indicators(trend)),
        trend_state=trend.state,
        trend_detail=STATE_DETAIL[trend.state],
        trend_changes=trend.changes,
        note=note,
        company=_company(paths, market, key, holding, has_history=bool(bars)),
        news=company_news(
            paths,
            market,
            key,
            name,
            is_fund=holding is not None and holding.instrument in {"etf", "fund"},
            today=today,
        ),
    )


def _company(
    paths: WebPaths,
    market: MarketData,
    ticker: str,
    holding: Holding | None,
    *,
    has_history: bool,
) -> CompanyCard:
    """The saved profile. Its gaps are filled from the ratios and a saved suggestion."""

    live = dashboard_market(paths) == "yfinance"
    reader = getattr(market, "profile", None)
    found = reader(ticker) if callable(reader) else None
    profile = found if isinstance(found, Profile) else None
    facts = market.fundamentals(ticker)
    # Without a market value the currency there may be a default and not a fact.
    currency = facts.currency if facts.market_cap is not None else ""
    basics = Profile(
        sector="" if facts.sector == "Unknown" else facts.sector,
        country=facts.country,
        currency=currency or (holding.currency if holding is not None else ""),
        market_cap=facts.market_cap,
        dividend_yield=facts.dividend_yield,
    )
    profile = merge_profiles(profile, _suggested(paths, ticker, live)) or Profile()
    profile = merge_profiles(profile, basics) or profile
    linked = live and has_history and not looks_like_isin(ticker)
    return company_card(profile, ticker if linked else "")


def _suggested(paths: WebPaths, ticker: str, live: bool) -> Profile | None:
    """What a suggestion told about the name, for one that no price refresh has read yet."""

    try:
        days = load_days(suggestions_path(paths))
    except SuggestionError:
        return None
    return next(
        (
            item.profile
            for day in days
            if (day.source != "fixture") == live
            for item in day.items
            if item.ticker == ticker and item.profile is not None
        ),
        None,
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
    except (PortfolioError, FileNotFoundError):
        return None


def known_tickers(paths: WebPaths) -> frozenset[str]:
    """Every ticker ``load_stock`` has a page for."""

    portfolio = _portfolio(paths)
    held = {item.ticker.upper() for item in portfolio.holdings} if portfolio is not None else set()
    return frozenset(held | _watched(paths) | _traded(paths))


def _watched(paths: WebPaths) -> set[str]:
    try:
        return {item.ticker.upper() for item in load_watchlist(paths.watchlist_path)}
    except WatchlistError:
        return set()


def _traded(paths: WebPaths) -> set[str]:
    """Names bought or sold. A bare ISIN has no prices or facts, so it gets no page."""

    names = traded_tickers(read_trades(paths.transactions_path))
    return {ticker for ticker in names if ticker and not looks_like_isin(ticker)}


def indicator_row(item: Indicator) -> IndicatorRow:
    if item.value is None:
        shown = "—"
        tone = ""
    elif item.unit == "multiple":
        shown = f"{item.value:.2f}×"
        tone = ""
    elif item.unit == "ratio":
        shown = f"{item.value:.2f}"
        tone = ""
    elif item.unit == "change":
        shown = percent(item.value, signed=True)
        tone = "up" if item.value > 0 else "down" if item.value < 0 else ""
    else:
        shown = percent(item.value)
        tone = "down" if item.value < 0 else ""
    when = item.as_of.isoformat() if item.as_of else "—"
    return IndicatorRow(item.label, shown, item.source, when, tone, item.detail)
