"""Live dashboard figures. None of them come from the model."""

from dataclasses import dataclass
from datetime import date

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from investment_signals.plugins.investing.market import FixtureMarket, MarketDataError
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio
from investment_signals.plugins.investing.risk import RiskError, compute_risk
from investment_signals.plugins.investing.tax_view import build_tax_view
from investment_signals.web.format import account_fi, fi_eur, fi_pct
from investment_signals.web.paths import WebPaths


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


@dataclass(frozen=True)
class Dashboard:
    name: str
    as_of: str
    total: str
    cash: str
    window_return: str
    return_class: str
    tax_estimate: str
    headroom: str
    realized_gains: str
    realized_losses: str
    taxable: str
    exemption: str
    rows: tuple[HoldingRow, ...]
    unpriced: tuple[str, ...]
    hints: tuple[str, ...]
    error: str | None


def load_dashboard(paths: WebPaths) -> Dashboard:
    """Mark the private portfolio to the fixture and attach the tax view."""

    try:
        portfolio = load_portfolio(paths.portfolio_path)
    except PortfolioError as exc:
        return _empty(str(exc))
    market = FixtureMarket(paths.market_dir)
    priced: list[Holding] = []
    unpriced: list[str] = []
    for holding in portfolio.holdings:
        if _has_price(market, holding):
            priced.append(holding)
        else:
            unpriced.append(holding.ticker)
    risk = None
    error = None
    if priced:
        covered = Portfolio(
            name=portfolio.name,
            base_currency=portfolio.base_currency,
            cash_eur=portfolio.cash_eur,
            holdings=priced,
        )
        try:
            prices = {item.ticker: market.history(item.ticker) for item in priced}
            fx = {
                item.currency: market.fx(item.currency) for item in priced if item.currency != "EUR"
            }
            sectors = {item.ticker: market.fundamentals(item.ticker).sector for item in priced}
            risk = compute_risk(covered, prices, fx, sectors)
        except (MarketDataError, RiskError) as exc:
            error = str(exc)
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
    if risk is not None:
        for snapshot in risk.holdings:
            pnl_class = "flat"
            if snapshot.unrealized_pnl_eur > 0:
                pnl_class = "up"
            elif snapshot.unrealized_pnl_eur < 0:
                pnl_class = "down"
            rows.append(
                HoldingRow(
                    ticker=snapshot.ticker,
                    name=snapshot.name,
                    shares=_shares(snapshot.shares),
                    price=f"{snapshot.price:,.2f} {snapshot.currency}",
                    value=fi_eur(snapshot.market_value_eur),
                    pnl=fi_eur(snapshot.unrealized_pnl_eur),
                    pnl_class=pnl_class,
                    weight=fi_pct(snapshot.weight),
                    account=account_fi(
                        next(item.account for item in priced if item.ticker == snapshot.ticker)
                    ),
                )
            )
    return_class = "flat"
    window = "—"
    if risk is not None:
        window = fi_pct(risk.window_return)
        if risk.window_return > 0:
            return_class = "up"
        elif risk.window_return < 0:
            return_class = "down"
    if tax.exemption and tax.losses_nondeductible:
        exemption = "Voitot verovapaita ja tappiot vähennyskelvottomia (molemmat alle 1 000 €)."
    elif tax.exemption:
        exemption = (
            "Pienluovutuksen verovapaus koskee voittoja. Tappio voi silti olla vähennyskelpoinen."
        )
    elif tax.has_transactions:
        exemption = "Pienluovutuksen raja on täynnä."
    else:
        exemption = "Tapahtumatiedostoa ei ole, joten realisoitunutta veroa ei lasketa."
    return Dashboard(
        name=portfolio.name,
        as_of=as_of.isoformat(),
        total=fi_eur(risk.total_value_eur) if risk is not None else "—",
        cash=fi_eur(portfolio.cash_eur),
        window_return=window,
        return_class=return_class,
        tax_estimate=fi_eur(float(tax.tax_after_credit_eur)) if tax.has_transactions else "—",
        headroom=fi_eur(float(tax.headroom_eur)),
        realized_gains=fi_eur(float(tax.realized_gains_eur)) if tax.has_transactions else "—",
        realized_losses=fi_eur(float(tax.realized_losses_eur)) if tax.has_transactions else "—",
        taxable=fi_eur(float(tax.taxable_income_eur)) if tax.has_transactions else "—",
        exemption=exemption,
        rows=tuple(rows),
        unpriced=tuple(unpriced),
        hints=tuple(_hint_fi(hint.ticker, hint.deductible, risk) for hint in tax.hints),
        error=error,
    )


def _has_price(market: FixtureMarket, holding: Holding) -> bool:
    try:
        if not market.history(holding.ticker):
            return False
        if holding.currency != "EUR":
            market.fx(holding.currency)
    except MarketDataError:
        return False
    return True


def _empty(message: str) -> Dashboard:
    return Dashboard(
        name="Salkku",
        as_of="—",
        total="—",
        cash="—",
        window_return="—",
        return_class="flat",
        tax_estimate="—",
        headroom="—",
        realized_gains="—",
        realized_losses="—",
        taxable="—",
        exemption=message,
        rows=(),
        unpriced=(),
        hints=(),
        error=message,
    )


def _hint_fi(ticker: str, deductible: bool, risk: object) -> str:
    amount = "tappiolla"
    if risk is not None:
        for snapshot in risk.holdings:  # type: ignore[attr-defined]
            if snapshot.ticker == ticker:
                amount = fi_eur(snapshot.unrealized_pnl_eur)
                break
    if deductible:
        return (
            f"{ticker} on {amount} hankintamenoon nähden. "
            "Myynti viimeisimmällä hinnalla realisoisi tappion todellisella hankintamenolla, "
            "eikä pienluovutuksen raja poistaisi vähennystä. Tämä ei ole myyntisuositus."
        )
    return (
        f"{ticker} on {amount} hankintamenoon nähden. "
        "Myynti ei olisi vähennyskelpoinen, koska luovutushinnat ja hankintamenot "
        "pysyisivät enintään 1 000 eurossa. Tämä ei ole myyntisuositus."
    )


def _shares(value: float) -> str:
    if value == int(value):
        return f"{int(value):,}".replace(",", " ")
    return f"{value:,.4f}".replace(",", " ").rstrip("0").rstrip(".")
