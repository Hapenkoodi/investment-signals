"""Live dashboard figures. None of them come from the model."""

import contextlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import is_equity_savings_account
from investment_signals.plugins.investing.alerts import FRESH_DAYS
from investment_signals.plugins.investing.benchmarks import Benchmark, benchmark
from investment_signals.plugins.investing.currency_risk import CurrencyRisk, currency_risk
from investment_signals.plugins.investing.dividends import dividend_forecast
from investment_signals.plugins.investing.fees import fund_costs
from investment_signals.plugins.investing.lookthrough import (
    portfolio_exposure,
    resolve_allocation,
)
from investment_signals.plugins.investing.manual_prices import (
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError, build_market
from investment_signals.plugins.investing.models import Bar, Holding, Portfolio, RiskReport
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.positions import read_trades
from investment_signals.plugins.investing.price_store import (
    REFRESH_DAYS,
    DiskMarket,
    PriceStore,
    ReadOnceMarket,
    refresh_store,
    schedule_price_refresh,
    yfinance_bars,
    yfinance_history,
    yfinance_info,
)
from investment_signals.plugins.investing.risk import RiskError, compute_risk, euro_value_series
from investment_signals.plugins.investing.sentiment import SentimentGauge, market_gauge
from investment_signals.plugins.investing.tax_view import build_tax_view
from investment_signals.plugins.investing.trends import FALLING, MIXED, RISING, price_trend
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.settings import SettingsError, effective_settings, try_stored
from investment_signals.web import periods
from investment_signals.web.format import (
    account_label,
    instrument_label,
    money,
    percent,
    share_count,
)
from investment_signals.web.paths import WebPaths, price_store_path

# Yahoo may mean pence or cents with these, and the saved code does not tell which.
MINOR_UNITS = frozenset(("GBP", "GBX", "ILA", "ZAC"))


@dataclass(frozen=True)
class ExposureRow:
    """One fund or ETF and whether its split was available."""

    ticker: str
    name: str
    sectors: str
    countries: str
    source: str
    as_of: str


@dataclass(frozen=True)
class FundCostRow:
    """One fund or ETF on the dashboard. A missing charge is an empty cell."""

    ticker: str
    name: str
    charge: str
    annual: str
    source: str
    as_of: str


@dataclass(frozen=True)
class DividendForecastRow:
    """One holding on the dividend forecast. A missing amount is an empty cell."""

    ticker: str
    name: str
    gross: str
    rule: str
    after_tax: str
    source: str
    as_of: str


@dataclass(frozen=True)
class GaugeRow:
    """One sentiment component, already formatted for the dashboard."""

    name: str
    reading: str
    score: str
    source: str
    as_of: str
    method: str


@dataclass(frozen=True)
class HoldingRow:
    ticker: str
    name: str
    shares: str
    price: str
    value: str
    pnl: str
    pnl_class: str
    weight: str
    account: str
    instrument: str


@dataclass(frozen=True)
class CurrencyRow:
    """One currency, or the sum of them. An unknown rate change is empty."""

    currency: str
    value: str
    share: str
    rate_change: str
    rate_class: str
    effect: str
    effect_share: str


@dataclass(frozen=True)
class TrendRow:
    """The price trend of one holding. A figure the history is too short for is empty."""

    ticker: str
    name: str
    state: str
    quarter: str
    quarter_class: str
    versus_long: str
    long_class: str
    versus_high: str
    changes: str
    as_of: str


@dataclass(frozen=True)
class Dashboard:
    name: str
    as_of: str
    total: str
    cash: str
    window_return: str
    return_class: str
    day_change: str
    day_class: str
    unrealized: str
    unrealized_class: str
    tax_estimate: str
    headroom: str
    realized_gains: str
    realized_losses: str
    taxable: str
    exemption: str
    rows: tuple[HoldingRow, ...]
    unpriced: tuple[str, ...]
    hints: tuple[str, ...]
    harvest: tuple["HarvestRow", ...]
    warnings: tuple[str, ...]
    error: str | None
    display_note: str = ""
    window_label: str = "Change"
    window_since: str = ""
    period: str = "6m"
    price_note: str = ""
    fund_rows: tuple[FundCostRow, ...] = ()
    fund_total: str = ""
    fund_note: str = ""
    exposure_rows: tuple[ExposureRow, ...] = ()
    exposure_note: str = ""
    dividend_rows: tuple[DividendForecastRow, ...] = ()
    dividend_total: str = ""
    dividend_note: str = ""
    gauge_score: str = ""
    gauge_label: str = ""
    gauge_width: str = "0"
    gauge_note: str = ""
    gauge_rows: tuple[GaugeRow, ...] = ()
    trend_rows: tuple[TrendRow, ...] = ()
    trend_summary: str = ""
    currency_rows: tuple[CurrencyRow, ...] = ()
    currency_summary: str = ""
    currency_funds: str = ""


def load_dashboard(paths: WebPaths, period: str = periods.DEFAULT) -> Dashboard:
    """Mark the private portfolio to the fixture and attach the tax view.

    ``period`` is a code from ``periods.PERIODS``. Prices are trimmed to it,
    so the change and the value series cover the same span.
    """

    try:
        portfolio = view_portfolio(paths)
    except PortfolioError as exc:
        return _empty(str(exc))
    market = open_market(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, unpriced = mark_portfolio(
        portfolio, market, book
    )
    # Before the prices are trimmed, because an average needs more than a short period.
    trend_rows = _trend_rows(priced, prices)
    saved_fx = fx
    chosen = periods.parse(period)
    requested = periods.start_of(chosen, periods.latest_day(prices, date.today()))
    prices, fx = periods.trim_all(prices, fx, requested)
    code, rate, display_note = _display(paths, fx)
    risk = None
    error = None
    day_change = "—"
    day_class = "flat"
    if priced:
        covered = Portfolio(
            name=portfolio.name,
            base_currency=portfolio.base_currency,
            cash_eur=portfolio.cash_eur,
            holdings=priced,
        )
        try:
            risk = compute_risk(
                covered,
                prices,
                fx,
                sectors,
                euro_marks=marks,
                mark_as_of=mark_as_of,
            )
            exposure = portfolio_exposure(risk.holdings, priced, sectors, market)
            risk = compute_risk(
                covered,
                prices,
                fx,
                sectors,
                euro_marks=marks,
                mark_as_of=mark_as_of,
                sector_weights=list(exposure.sectors),
                country_weights=list(exposure.countries),
            )
            series = euro_value_series(covered, prices, fx, euro_marks=marks, mark_as_of=mark_as_of)
        except (MarketDataError, RiskError) as exc:
            error = str(exc)
            series = []
        if len(series) >= 2 and series[-2][1] != 0:
            step = series[-1][1] / series[-2][1] - 1.0
            day_change = percent(step, signed=True)
            day_class = _tone(step)
    report = None
    if paths.transactions_path.exists():
        try:
            report = calculate_taxes(load_transactions(paths.transactions_path))
        except TaxInputError as exc:
            error = str(exc)
    as_of = risk.as_of if risk is not None else date.today()
    tax = build_tax_view(
        as_of=as_of,
        holdings=list(risk.holdings) if risk is not None else [],
        report=report,
    )
    rows: list[HoldingRow] = []
    unrealized_value = 0.0
    by_ticker = {item.ticker: item for item in priced}
    if risk is not None:
        for snapshot in risk.holdings:
            source = by_ticker[snapshot.ticker]
            unrealized_value += snapshot.unrealized_pnl_eur
            rows.append(
                HoldingRow(
                    ticker=snapshot.ticker,
                    name=snapshot.name,
                    shares=share_count(snapshot.shares),
                    price=f"{snapshot.price:,.2f} {snapshot.currency}",
                    value=money(snapshot.market_value_eur / rate, code=code),
                    pnl=money(snapshot.unrealized_pnl_eur / rate, signed=True, code=code),
                    pnl_class=_tone(snapshot.unrealized_pnl_eur),
                    weight=percent(snapshot.weight),
                    account=account_label(source.account),
                    instrument=instrument_label(source.instrument),
                )
            )
    currencies = (
        currency_risk(risk.holdings, priced, portfolio.cash_eur, saved_fx)
        if risk is not None
        else CurrencyRisk()
    )
    window = "—"
    return_class = "flat"
    window_label = "Change"
    window_since = ""
    if risk is not None:
        window = percent(risk.window_return, signed=True)
        return_class = _tone(risk.window_return)
        window_label, window_since = periods.label(chosen, risk.window_start, requested)
    values = (
        {item.ticker: item.market_value_eur for item in risk.holdings} if risk is not None else {}
    )
    costs = fund_costs(list(portfolio.holdings), values, market)
    exposure_rows = tuple(
        _exposure_row(holding, market)
        for holding in portfolio.holdings
        if holding.instrument in {"etf", "fund"}
    )
    exposure_note = (
        "A fund is split by country and sector when an allocation is known. "
        "The price source is used when it has a split. Otherwise the split entered "
        "on the holding is used. A missing split is left blank, and that fund stays "
        "in the ETF or Fund group."
    )
    fund_rows = tuple(_fund_row(item) for item in costs.rows)
    fund_total = ""
    fund_note = ""
    if costs.rows:
        if costs.annual_eur is None:
            fund_total = "No ongoing charge is known, so the yearly cost is blank."
        else:
            fund_total = f"Costs about {money(costs.annual_eur)} a year."
        fund_note = (
            "The yearly amount is the ongoing charge times the current euro value. "
            "It is an estimate, not a bill. A missing charge is left blank."
        )
        if costs.missing:
            fund_note += (
                f" {costs.missing} "
                f"{'fund or ETF has' if costs.missing == 1 else 'funds or ETFs have'} "
                "no charge, so they are left out of the total."
            )
    fx_rates = {item.ticker: item.fx_to_eur for item in risk.holdings} if risk is not None else {}
    forecast = dividend_forecast(list(portfolio.holdings), fx_rates, market)
    dividend_rows = tuple(_dividend_row(item) for item in forecast.rows)
    dividend_total = ""
    dividend_note = ""
    if forecast.rows:
        if forecast.gross_eur is None or forecast.after_tax_eur is None:
            dividend_total = "No dividend amount is known, so the 12-month estimate is blank."
        else:
            dividend_total = (
                f"Estimate: about {money(forecast.gross_eur)} before tax and "
                f"{money(forecast.after_tax_eur)} after tax over the next 12 months."
            )
        dividend_note = (
            "The amount is an estimate. It is the share count times the annual dividend "
            "per share, converted to euros. A listed share is 85 percent taxable. An ETF "
            "distribution and a fund profit share are 100 percent taxable. After tax uses "
            "the 30 percent basic rate on that taxable share. The 34 percent bracket and "
            "foreign withholding are not applied. A missing amount is left blank."
        )
    gauge = market_gauge(market)
    gauge_rows = _gauge_rows(gauge)
    gauge_note = _gauge_note(gauge)
    if forecast.missing:
        dividend_note += (
            f" {forecast.missing} "
            f"{'holding has' if forecast.missing == 1 else 'holdings have'} "
            "no dividend amount, so they are left out of the total."
        )
    if tax.exemption and tax.losses_nondeductible:
        exemption = (
            "Gains are tax-free and losses are non-deductible (both sides are at most 1,000 EUR)."
        )
    elif tax.exemption:
        exemption = "The small-sales exemption covers gains. A loss can still be deductible."
    elif tax.has_transactions:
        exemption = "The small-sales limit is used up."
    else:
        exemption = "There is no transaction file, so realized tax is not calculated."
    unrealized = "—"
    unrealized_class = "flat"
    if risk is not None:
        unrealized = money(unrealized_value / rate, signed=True, code=code)
        unrealized_class = _tone(unrealized_value)
    return Dashboard(
        window_label=window_label,
        window_since=window_since,
        period=chosen.code,
        name=portfolio.name,
        as_of=as_of.isoformat(),
        total=money(risk.total_value_eur / rate, code=code) if risk is not None else "—",
        cash=money(portfolio.cash_eur / rate, code=code),
        window_return=window,
        return_class=return_class,
        day_change=day_change,
        day_class=day_class,
        unrealized=unrealized,
        unrealized_class=unrealized_class,
        tax_estimate=money(float(tax.tax_after_credit_eur)) if tax.has_transactions else "—",
        headroom=money(float(tax.headroom_eur)),
        realized_gains=money(float(tax.realized_gains_eur)) if tax.has_transactions else "—",
        realized_losses=money(float(tax.realized_losses_eur)) if tax.has_transactions else "—",
        taxable=money(float(tax.taxable_income_eur)) if tax.has_transactions else "—",
        exemption=exemption,
        rows=tuple(rows),
        unpriced=tuple(unpriced),
        hints=tuple(_hint(hint.ticker, hint.deductible, risk) for hint in tax.hints),
        harvest=tuple(_harvest_row(hint.ticker, hint.deductible, risk) for hint in tax.hints),
        warnings=tuple(_osa_warnings(portfolio)),
        error=error,
        display_note=display_note,
        price_note=_price_note(market, as_of),
        fund_rows=fund_rows,
        fund_total=fund_total,
        fund_note=fund_note,
        exposure_rows=exposure_rows,
        exposure_note=exposure_note,
        dividend_rows=dividend_rows,
        dividend_total=dividend_total,
        dividend_note=dividend_note,
        gauge_score="" if gauge.score is None else str(gauge.score),
        gauge_label=gauge.label,
        gauge_width="0" if gauge.score is None else str(gauge.score),
        gauge_note=gauge_note,
        gauge_rows=gauge_rows,
        trend_rows=trend_rows,
        trend_summary=_trend_summary(trend_rows, len(portfolio.holdings)),
        currency_rows=_currency_rows(currencies, rate, code),
        currency_summary="" if risk is None else _currency_summary(currencies),
        currency_funds=percent(currencies.euro_funds) if currencies.euro_funds else "",
    )


def _currency_rows(found: CurrencyRisk, rate: float, code: str) -> tuple[CurrencyRow, ...]:
    rows = [
        CurrencyRow(
            currency=row.currency,
            value=money(row.value_eur / rate, code=code),
            share=percent(row.share),
            rate_change=_change(row.rate_change),
            rate_class=_tone(row.rate_change or 0),
            effect=money(row.effect_eur / rate, signed=True, code=code),
            effect_share=percent(row.effect, signed=True),
        )
        for row in found.rows
    ]
    if len(rows) > 1:
        rows.append(
            CurrencyRow(
                currency="Together",
                value=money(sum(row.value_eur for row in found.rows) / rate, code=code),
                share=percent(found.share),
                rate_change="",
                rate_class="flat",
                effect=money(found.effect_eur / rate, signed=True, code=code),
                effect_share=percent(found.effect, signed=True),
            )
        )
    return tuple(rows)


def _currency_summary(found: CurrencyRisk) -> str:
    if not found.rows:
        return "Every holding is priced in euros."
    return (
        f"{percent(found.share)} of the portfolio, cash included, "
        "is priced in other currencies than the euro."
    )


def _trend_rows(
    holdings: Sequence[Holding], prices: Mapping[str, Sequence[Bar]]
) -> tuple[TrendRow, ...]:
    """One row for each holding with a price history, the ones with news first."""

    latest = periods.latest_day(prices, date.min)
    rows = []
    for holding in holdings:
        trend = price_trend(prices.get(holding.ticker, ()))
        if trend.as_of is None:
            continue
        # The last five sessions of a name that stopped trading are not news.
        fresh = trend.as_of >= latest - timedelta(days=FRESH_DAYS)
        rows.append(
            TrendRow(
                ticker=holding.ticker,
                name=holding.name,
                state=trend.state,
                quarter=_change(trend.quarter),
                quarter_class=_tone(trend.quarter or 0),
                versus_long=_change(trend.versus_long),
                long_class=_tone(trend.versus_long or 0),
                versus_high=_change(trend.versus_high),
                changes="; ".join(trend.changes) if fresh else "",
                as_of=trend.as_of.isoformat(),
            )
        )
    return tuple(sorted(rows, key=lambda row: not row.changes))


def _change(value: float | None) -> str:
    return "" if value is None else percent(value, signed=True)


def _trend_summary(rows: Sequence[TrendRow], holdings: int) -> str:
    counts = [
        (sum(row.state == RISING for row in rows), "rising"),
        (sum(row.state == FALLING for row in rows), "falling"),
        (sum(row.state == MIXED for row in rows), "mixed"),
        (holdings - sum(bool(row.state) for row in rows), "without enough price history"),
    ]
    text = ", ".join(f"{count} {word}" for count, word in counts if count)
    return f"{text}." if text else ""


def _gauge_rows(gauge: SentimentGauge) -> tuple[GaugeRow, ...]:
    return tuple(
        GaugeRow(
            name=factor.name,
            reading=factor.reading or "—",
            score="—" if factor.score is None else str(factor.score),
            source=factor.source,
            as_of="" if factor.as_of is None else factor.as_of.isoformat(),
            method=factor.method,
        )
        for factor in gauge.factors
    )


def _gauge_note(gauge: SentimentGauge) -> str:
    if gauge.score is None:
        return gauge.note
    used = "component" if gauge.used == 1 else "components"
    return f"{gauge.note} The score is the average of {gauge.used} {used}."


def _weight_line(weights: tuple[tuple[str, float], ...]) -> str:
    return ", ".join(f"{name} {weight * 100:.1f}%" for name, weight in weights)


def _exposure_row(holding: object, market: object) -> ExposureRow:
    from investment_signals.plugins.investing.models import Holding

    assert isinstance(holding, Holding)
    allocation = resolve_allocation(holding, market)
    sectors = ""
    countries = ""
    source = ""
    as_of = ""
    if allocation is not None:
        sectors = _weight_line(allocation.sectors)
        countries = _weight_line(allocation.countries)
        source = allocation.source
        as_of = allocation.as_of.isoformat() if allocation.as_of else ""
    return ExposureRow(
        ticker=holding.ticker,
        name=holding.name,
        sectors=sectors,
        countries=countries,
        source=source,
        as_of=as_of,
    )


def _dividend_row(item: object) -> DividendForecastRow:
    from investment_signals.plugins.investing.dividends import DividendRow

    assert isinstance(item, DividendRow)
    gross = ""
    rule = ""
    after_tax = ""
    source = ""
    as_of = ""
    if item.quote.per_share is not None:
        source = item.quote.source
        as_of = item.quote.as_of.isoformat() if item.quote.as_of else ""
        rule = item.rule
    if item.gross_eur is not None:
        gross = money(item.gross_eur)
    if item.after_tax_eur is not None:
        after_tax = money(item.after_tax_eur)
    return DividendForecastRow(
        ticker=item.ticker,
        name=item.name,
        gross=gross,
        rule=rule,
        after_tax=after_tax,
        source=source,
        as_of=as_of,
    )


def _fund_row(item: object) -> FundCostRow:
    from investment_signals.plugins.investing.fees import FundCost

    assert isinstance(item, FundCost)
    charge = ""
    annual = ""
    source = ""
    as_of = ""
    if item.charge.ratio is not None:
        charge = f"{item.charge.ratio * 100:.2f}%"
        source = item.charge.source
        as_of = item.charge.as_of.isoformat() if item.charge.as_of else ""
    if item.annual_eur is not None:
        annual = money(item.annual_eur)
    return FundCostRow(
        ticker=item.ticker,
        name=item.name,
        charge=charge,
        annual=annual,
        source=source,
        as_of=as_of,
    )


def _osa_warnings(portfolio: Portfolio) -> list[str]:
    warnings: list[str] = []
    for holding in portfolio.holdings:
        if holding.instrument not in {"etf", "fund"}:
            continue
        if not is_equity_savings_account(holding.account):
            continue
        kind = "an ETF" if holding.instrument == "etf" else "a fund"
        warnings.append(
            f"{holding.ticker} is recorded as {kind} on an equity savings account. "
            "That account may hold only listed shares, not fund units or ETFs."
        )
    return warnings


def _empty(message: str) -> Dashboard:
    return Dashboard(
        name="Portfolio",
        as_of="—",
        total="—",
        cash="—",
        window_return="—",
        return_class="flat",
        day_change="—",
        day_class="flat",
        unrealized="—",
        unrealized_class="flat",
        tax_estimate="—",
        headroom="—",
        realized_gains="—",
        realized_losses="—",
        taxable="—",
        exemption=message,
        rows=(),
        unpriced=(),
        hints=(),
        harvest=(),
        warnings=(),
        error=message,
        display_note="",
    )


@dataclass(frozen=True)
class HarvestRow:
    """One holding below its cost, for the dashboard's loss-harvest table."""

    ticker: str
    amount: str
    deductible: bool


def _harvest_row(ticker: str, deductible: bool, risk: object) -> HarvestRow:
    amount = "below cost"
    if risk is not None:
        for snapshot in risk.holdings:  # type: ignore[attr-defined]
            if snapshot.ticker == ticker:
                amount = money(snapshot.unrealized_pnl_eur, signed=True)
                break
    return HarvestRow(ticker=ticker, amount=amount, deductible=deductible)


def _hint(ticker: str, deductible: bool, risk: object) -> str:
    amount = "at a loss"
    if risk is not None:
        for snapshot in risk.holdings:  # type: ignore[attr-defined]
            if snapshot.ticker == ticker:
                amount = money(snapshot.unrealized_pnl_eur, signed=True)
                break
    if deductible:
        return (
            f"{ticker} is {amount} versus its cost. "
            "A sale at the latest price would realize the loss at actual cost, "
            "and the small-sales limit would not remove the deduction. "
            "This is not a sell recommendation."
        )
    return (
        f"{ticker} is {amount} versus its cost. "
        "A sale would not be deductible, because sale prices and acquisition costs "
        "would stay at most 1,000 euros. This is not a sell recommendation."
    )


def holdings_from_trades(paths: WebPaths) -> bool:
    try:
        stored, _error = try_stored(paths.settings_path)
        return effective_settings(stored).holdings_from_transactions
    except SettingsError:
        return False


def view_portfolio(paths: WebPaths) -> Portfolio:
    """The portfolio the dashboard shows. Raises ``PortfolioError``.

    With ``holdings_from_transactions`` on, units and cost come from the open
    lots in the transactions file. A trade file the tax library cannot read
    leaves the portfolio file's numbers in place.
    """

    from investment_signals.plugins.investing.positions import from_transactions

    portfolio = load_portfolio(paths.portfolio_path)
    if not holdings_from_trades(paths):
        return portfolio
    try:
        return from_transactions(portfolio, read_trades(paths.transactions_path))
    except TaxInputError:
        return portfolio


def marked_holdings(
    paths: WebPaths, market: MarketData | None = None
) -> tuple[Portfolio, RiskReport | None, list[str]]:
    """The portfolio, its marked holdings, and the tickers without a price.

    Raises ``PortfolioError``, ``MarketDataError``, or ``RiskError``.
    """

    portfolio = view_portfolio(paths)
    market = market or open_market(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, unpriced = mark_portfolio(
        portfolio, market, book
    )
    if not priced:
        return portfolio, None, unpriced
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    risk = compute_risk(covered, prices, fx, sectors, euro_marks=marks, mark_as_of=mark_as_of)
    return portfolio, risk, unpriced


def unit_prices(risk: RiskReport | None) -> dict[str, Decimal]:
    """The latest euro price of one unit, by ticker."""

    if risk is None:
        return {}
    return {
        item.ticker: (Decimal(str(item.market_value_eur)) / Decimal(str(item.shares))).quantize(
            Decimal("0.0001")
        )
        for item in risk.holdings
        if item.shares > 0
    }


def open_market(paths: WebPaths) -> MarketData:
    """The market the dashboard reads.

    A fixture is the example files. A live source is the SQLite file of
    saved prices, and a refresh of those prices starts in the background.
    The request itself does not call the network.
    """

    kind = dashboard_market(paths)
    if kind != "yfinance":
        return build_market(kind, paths.market_dir)
    store = PriceStore(price_store_path(paths))
    schedule_price_refresh(store, _refresh_names(paths), _refresh_currencies(paths, store))
    return DiskMarket(store)


def saved_market(paths: WebPaths) -> MarketData:
    """The same market without a refresh, for a check that must not call the network."""

    kind = dashboard_market(paths)
    if kind != "yfinance":
        return build_market(kind, paths.market_dir)
    return ReadOnceMarket(PriceStore(price_store_path(paths)))


def refreshed_market(paths: WebPaths) -> MarketData:
    """The same market after its prices are fetched, for a command that can wait.

    A price that cannot be fetched keeps its saved history, with its old date.
    """

    kind = dashboard_market(paths)
    if kind != "yfinance":
        return build_market(kind, paths.market_dir)
    store = PriceStore(price_store_path(paths))
    today = date.today()
    refresh_store(
        store,
        _refresh_names(paths),
        _refresh_currencies(paths, store),
        start=today - timedelta(days=REFRESH_DAYS),
        end=today,
        fetch_bars=yfinance_bars,
        fetch_info=yfinance_info,
        fetch_history=yfinance_history,
    )
    return DiskMarket(store)


def _refresh_names(paths: WebPaths) -> list[str]:
    names: list[str] = []
    try:
        portfolio = load_portfolio(paths.portfolio_path)
    except PortfolioError:
        portfolio = None
    if portfolio is not None:
        names.extend(item.ticker for item in portfolio.holdings)
    with contextlib.suppress(WatchlistError):
        names.extend(item.ticker for item in load_watchlist(paths.watchlist_path))
    names.extend(_recently_traded(paths))
    names.extend(("^VIX", "^GSPC", "RSP", "SPY"))
    index = chosen_benchmark(paths)
    if index is not None:
        names.append(index.symbol)
    return names


def _refresh_currencies(paths: WebPaths, store: PriceStore) -> list[str]:
    try:
        portfolio = load_portfolio(paths.portfolio_path)
    except PortfolioError:
        return []
    index = chosen_benchmark(paths)
    codes = [item.currency for item in portfolio.holdings]
    codes.extend(_recently_traded(paths).values())
    if index is not None:
        codes.append(index.currency)
    # The Targets page tells how many units of a watchlist name a sum would buy.
    with contextlib.suppress(WatchlistError):
        for item in load_watchlist(paths.watchlist_path):
            profile = store.profile(item.ticker)
            if profile is not None and profile.currency not in MINOR_UNITS | {""}:
                codes.append(profile.currency)
    return list(dict.fromkeys(codes))


def _recently_traded(paths: WebPaths) -> dict[str, str]:
    """Names traded within the saved history and their currencies.

    A name sold since then still belongs to the return of the days it was held.
    """

    first = date.today() - timedelta(days=REFRESH_DAYS)
    return {
        row.ticker.strip().upper(): row.currency
        for row in read_trades(paths.transactions_path)
        if row.action in {"buy", "sell"} and row.trade_date >= first
    }


def chosen_benchmark(paths: WebPaths) -> Benchmark | None:
    """The index chosen in Settings, or None when it is turned off."""

    try:
        stored, _error = try_stored(paths.settings_path)
        return benchmark(effective_settings(stored).benchmark)
    except SettingsError:
        return None


def _price_note(market: MarketData, as_of: date) -> str:
    if isinstance(market, DiskMarket):
        saved = market.store.latest_day()
        if saved is None:
            return "No saved prices yet. A refresh is running in the background."
        return f"Prices as of {saved.isoformat()}, saved on this machine."
    return f"Prices as of {as_of.isoformat()}, from the example series."


def dashboard_market(paths: WebPaths) -> str:
    try:
        stored, _error = try_stored(paths.settings_path)
        return effective_settings(stored).market
    except SettingsError:
        return "fixture"


def _display(paths: WebPaths, fx: object) -> tuple[str, float, str]:
    try:
        stored, _error = try_stored(paths.settings_path)
        chosen = effective_settings(stored).base_currency
    except SettingsError:
        return "EUR", 1.0, ""
    if chosen == "EUR":
        return "EUR", 1.0, ""
    mapping = fx if isinstance(fx, dict) else {}
    bars = mapping.get(chosen) or []
    rate = getattr(bars[-1], "eur_per_unit", 0) if bars else 0
    if not rate:
        return (
            "EUR",
            1.0,
            f"No {chosen} rate is available, so values stay in EUR. Tax stays in EUR.",
        )
    return (
        chosen,
        float(rate),
        f"Portfolio values are shown in {chosen} at {float(rate):.4f} EUR per {chosen}. "
        "Tax stays in EUR.",
    )


def _tone(value: float) -> str:
    if value > 0:
        return "up"
    if value < 0:
        return "down"
    return "flat"
