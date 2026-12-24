"""The Analysis page: what the return and the risk are made of. No figure comes from the model."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from markupsafe import Markup

from investment_signals.plugins.investing.attribution import Attribution, attribute
from investment_signals.plugins.investing.lookthrough import portfolio_exposure
from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.models import FxBar, Portfolio
from investment_signals.plugins.investing.monthly import monthly_returns
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.plugins.investing.risk_shares import (
    WEEKS,
    Pair,
    Position,
    risk_picture,
    scenarios,
)
from investment_signals.plugins.investing.total_return import total_return
from investment_signals.web import periods, world_map
from investment_signals.web.charts import country_bars
from investment_signals.web.format import money, percent
from investment_signals.web.heatmaps import (
    MONTHS,
    CorrelationTable,
    YearRow,
    correlation_table,
    month_rows,
)
from investment_signals.web.paths import WebPaths
from investment_signals.web.performance import ReturnInputs, return_inputs
from investment_signals.web.snapshot import marked_holdings, open_market, view_portfolio

_SHOWN_PAIRS = 5


@dataclass(frozen=True)
class Cell:
    text: str
    tone: str = "flat"


@dataclass(frozen=True)
class PartRow:
    """One holding, or the sum of them."""

    ticker: str
    name: str
    euros: Cell
    total: Cell
    price: Cell
    fx: Cell
    dividends: Cell


@dataclass(frozen=True)
class CurrencyRow:
    currency: str
    fx: Cell
    total: Cell


@dataclass(frozen=True)
class ShareRow:
    ticker: str
    name: str
    weight: str
    share: str
    volatility: str
    more: bool  # Brings clearly more risk than its weight.


@dataclass(frozen=True)
class PairRow:
    left: str
    right: str
    correlation: str


@dataclass(frozen=True)
class ScenarioRow:
    title: str
    assumption: str
    euros: str
    share: str


@dataclass(frozen=True)
class AnalysisPage:
    period: periods.Period
    error: str = ""
    return_problem: str = ""
    span: str = ""
    time_weighted: Cell = Cell("")
    money_weighted: Cell = Cell("")
    euros: Cell = Cell("")
    parts: tuple[PartRow, ...] = ()
    parts_total: PartRow | None = None
    currencies: tuple[CurrencyRow, ...] = ()
    return_gaps: tuple[str, ...] = ()
    months: tuple[YearRow, ...] = ()
    month_names: tuple[str, ...] = MONTHS
    month_gaps: tuple[str, ...] = ()
    risk_problem: str = ""
    risk_span: str = ""
    volatility: str = ""
    shares: tuple[ShareRow, ...] = ()
    alike: tuple[PairRow, ...] = ()
    unlike: tuple[PairRow, ...] = ()
    average: str = ""
    correlations: CorrelationTable | None = None
    world: Markup = Markup("")
    countries: Markup = Markup("")
    not_drawn: tuple[str, ...] = ()
    risk_left_out: tuple[str, ...] = ()
    scenarios: tuple[ScenarioRow, ...] = ()
    unpriced: tuple[str, ...] = ()


def load_analysis(paths: WebPaths, code: str = periods.DEFAULT) -> AnalysisPage:
    period = periods.parse(code)
    try:
        portfolio = view_portfolio(paths)
    except PortfolioError as exc:
        return AnalysisPage(period, error=str(exc))
    market = open_market(paths)
    page = _returns(AnalysisPage(period), paths, portfolio, market)
    return _risk(page, paths, market)


def _returns(
    page: AnalysisPage, paths: WebPaths, portfolio: Portfolio, market: MarketData
) -> AnalysisPage:
    found = return_inputs(paths, portfolio, market)
    if found is None:
        return replace(page, return_problem="No prices with dividends are saved yet.")
    page = _months(page, found)
    start = periods.start_of(page.period, found.latest)
    whole = total_return(found.units, found.histories, found.rates, start, trades=found.trades)
    split = attribute(found.units, found.histories, found.rates, start, found.trades)
    if whole.total is None or split is None:
        return replace(page, return_problem="There are not enough saved prices for this period.")
    if not math.isclose(split.total, whole.total, abs_tol=1e-9):
        # Never show parts of another whole than the one on the Portfolio page.
        return replace(
            page, return_problem="The parts do not add up to the total return. This is a bug."
        )
    gaps = []
    if whole.left_out:
        gaps.append(f"Left out, because they have no price history: {_names(whole.left_out)}.")
    if whole.joined_late:
        gaps.append(f"Counted only from the first saved price: {_names(whole.joined_late)}.")
    if split.not_counted:
        gaps.append(
            "Not in the euros or the money-weighted return, because the trades do not lead to "
            f"the units held: {_names(split.not_counted)}."
        )
    return replace(
        page,
        span=f"{split.first.isoformat()} to {split.last.isoformat()}",
        time_weighted=_percent(whole.total),
        money_weighted=_percent(split.money_weighted),
        euros=_money(split.euros),
        parts=_part_rows(split),
        parts_total=PartRow(
            "",
            "Together",
            _money(split.euros),
            _points(split.total),
            _points(sum(part.price for part in split.parts)),
            _points(sum(part.fx for part in split.parts)),
            _points(sum(part.dividends for part in split.parts)),
        ),
        currencies=_currency_rows(split),
        return_gaps=tuple(gaps),
    )


def _months(page: AnalysisPage, found: ReturnInputs) -> AnalysisPage:
    """Each month of the saved prices. The chosen period does not change them."""

    start = min(history.closes[0].date for history in found.histories.values() if history.closes)
    whole = total_return(found.units, found.histories, found.rates, start, trades=found.trades)
    gaps = []
    if whole.left_out:
        gaps.append(f"Left out, because they have no price history: {_names(whole.left_out)}.")
    if whole.joined_late:
        gaps.append(f"Counted only from the first saved price: {_names(whole.joined_late)}.")
    return replace(page, months=month_rows(monthly_returns(whole.points)), month_gaps=tuple(gaps))


def _part_rows(split: Attribution) -> tuple[PartRow, ...]:
    euros = {gain.ticker: gain.euros for gain in split.gains}
    return tuple(
        PartRow(
            part.ticker,
            part.name,
            _money(euros.get(part.ticker)),
            _points(part.total),
            _points(part.price),
            _points(part.fx),
            _points(part.dividends),
        )
        for part in sorted(split.parts, key=lambda item: -item.total)
    )


def _currency_rows(split: Attribution) -> tuple[CurrencyRow, ...]:
    codes = dict.fromkeys(part.currency for part in split.parts)
    if set(codes) <= {"EUR"}:
        return ()
    rows = [
        (
            code,
            sum(part.fx for part in split.parts if part.currency == code),
            sum(part.total for part in split.parts if part.currency == code),
        )
        for code in codes
    ]
    rows.sort(key=lambda row: -row[2])
    rows.append(("Together", sum(row[1] for row in rows), sum(row[2] for row in rows)))
    return tuple(CurrencyRow(code, _points(fx), _points(total)) for code, fx, total in rows)


def _risk(page: AnalysisPage, paths: WebPaths, market: MarketData) -> AnalysisPage:
    try:
        portfolio, report, unpriced = marked_holdings(paths, market)
    except (PortfolioError, MarketDataError, RiskError) as exc:
        return replace(page, risk_problem=str(exc))
    if report is None or not report.holdings:
        return replace(page, risk_problem="No holding has a price.", unpriced=tuple(unpriced))
    values: dict[str, Position] = {}
    # A ticker on two accounts is one position here.
    for item in report.holdings:
        known = values.get(item.ticker)
        values[item.ticker] = Position(
            item.ticker,
            item.name,
            _currency(portfolio, item.ticker),
            item.market_value_eur + (known.value if known else 0.0),
        )
    positions = list(values.values())
    prices = {}
    rates: dict[str, Sequence[FxBar]] = {}
    for place in positions:
        try:
            prices[place.ticker] = market.history(place.ticker)
            if place.currency != "EUR" and place.currency not in rates:
                rates[place.currency] = market.fx(place.currency)
        except MarketDataError:
            continue
    total = report.total_value_eur
    picture = risk_picture(positions, prices, rates, total)
    exposure = portfolio_exposure(
        report.holdings,
        list(portfolio.holdings),
        {item.ticker: item.sector for item in report.holdings},
        market,
    )
    drawn = world_map.draw(exposure.countries)
    page = replace(
        page,
        unpriced=tuple(unpriced),
        world=drawn.svg,
        countries=country_bars(exposure.countries),
        not_drawn=drawn.not_drawn,
        scenarios=tuple(
            ScenarioRow(
                row.title,
                row.assumption,
                money(row.euros, signed=True),
                percent(row.euros / total, signed=True) if total else "",
            )
            for row in scenarios(positions, exposure.sectors, picture)
        ),
    )
    if picture is None:
        return replace(page, risk_problem="No holding has a year of saved prices yet.")
    pairs = picture.pairs
    return replace(
        page,
        risk_span=f"{picture.first.isoformat()} to {picture.last.isoformat()}, {WEEKS} weeks",
        volatility=percent(picture.volatility),
        shares=tuple(
            ShareRow(
                item.ticker,
                item.name,
                percent(item.weight),
                percent(item.share),
                percent(item.volatility),
                item.share > 1.5 * item.weight and item.share - item.weight > 0.02,
            )
            for item in picture.shares
        ),
        alike=_pair_rows(pairs[:_SHOWN_PAIRS]),
        # With few pairs, the two lists do not repeat each other.
        unlike=_pair_rows(pairs[_SHOWN_PAIRS:][::-1][:_SHOWN_PAIRS]),
        average="" if picture.average is None else _two(picture.average),
        correlations=correlation_table(
            [(item.ticker, item.name) for item in sorted(positions, key=lambda p: -p.value)], pairs
        ),
        risk_left_out=picture.left_out,
    )


def _currency(portfolio: Portfolio, ticker: str) -> str:
    return next(item.currency for item in portfolio.holdings if item.ticker == ticker)


def _pair_rows(pairs: Sequence[Pair]) -> tuple[PairRow, ...]:
    return tuple(PairRow(item.left, item.right, _two(item.correlation)) for item in pairs)


def _names(names: Sequence[str]) -> str:
    return ", ".join(names)


def _two(value: float) -> str:
    return f"{value:.2f}".replace("-", "−")


def _tone(value: float) -> str:
    shown = round(value, 4)
    return "up" if shown > 0 else "down" if shown < 0 else "flat"


def _percent(value: float | None) -> Cell:
    return Cell("—") if value is None else Cell(percent(value, signed=True), _tone(value))


def _points(value: float) -> Cell:
    """A part of a return, in percentage points with two decimals."""

    shown = round(value * 100, 2)
    sign = "+" if shown > 0 else "−" if shown < 0 else ""
    return Cell(f"{sign}{abs(shown):.2f}", _tone(value))


def _money(value: float | None) -> Cell:
    return Cell("—") if value is None else Cell(money(value, signed=True), _tone(value))
