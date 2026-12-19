"""Fund and ETF ongoing charges, and the yearly euro cost."""

import sqlite3
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from investment_signals.plugins.investing.fees import (
    Charge,
    annual_cost_eur,
    expense_ratio_from_info,
    fund_costs,
    plausible_ratio,
    resolve_charge,
)
from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.models import Holding
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio
from investment_signals.plugins.investing.positions import from_transactions
from investment_signals.plugins.investing.price_store import DiskMarket, PriceStore, refresh_store
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.snapshot import load_dashboard

ROOT = Path(__file__).resolve().parents[1]


def _fund(**overrides: object) -> Holding:
    values: dict[str, object] = {
        "ticker": "POHJOINEN",
        "name": "Pohjoinen Kasvurahasto",
        "shares": 100,
        "currency": "EUR",
        "cost_basis_eur": 1100,
        "account": "arvo-osuustili",
        "instrument": "fund",
    }
    values.update(overrides)
    return Holding(**values)  # type: ignore[arg-type]


class _Market:
    def __init__(self, charges: dict[str, Charge]) -> None:
        self._charges = charges

    def expense_ratio(self, ticker: str) -> Charge:
        return self._charges.get(ticker, Charge(None, "", None))


def test_a_known_charge_times_the_value_is_the_yearly_cost() -> None:
    assert annual_cost_eur(1000.0, 0.002) == 2.0
    market = _Market({"NORD.ETF": Charge(0.002, "Price source", date(2026, 12, 11))})
    holding = _fund(ticker="NORD.ETF", name="Nordic Equity ETF", instrument="etf")
    costs = fund_costs([holding], {"NORD.ETF": 1000.0}, market)
    assert costs.annual_eur == 2.0
    assert costs.rows[0].annual_eur == 2.0
    assert costs.missing == 0


def test_a_missing_charge_stays_blank_and_is_left_out_of_the_total() -> None:
    known = _fund(
        ticker="NORD.ETF",
        name="Nordic Equity ETF",
        instrument="etf",
        ongoing_charge_pct=0.20,
        ongoing_charge_date=date(2026, 12, 11),
    )
    unknown = _fund()
    costs = fund_costs(
        [known, unknown],
        {"NORD.ETF": 1000.0, "POHJOINEN": 1250.0},
        _Market({}),
    )
    assert costs.rows[1].charge.ratio is None
    assert costs.rows[1].annual_eur is None
    assert costs.annual_eur == 2.0
    assert costs.missing == 1


def test_the_price_source_wins_over_a_manual_charge() -> None:
    holding = _fund(ongoing_charge_pct=1.20, ongoing_charge_date=date(2026, 12, 1))
    market = _Market({"POHJOINEN": Charge(0.004, "Price source", date(2026, 12, 11))})
    charge = resolve_charge(holding, market)
    assert charge.ratio == 0.004
    assert charge.source == "Price source"


def test_a_manual_charge_is_used_when_the_source_has_none() -> None:
    holding = _fund(ongoing_charge_pct=1.20, ongoing_charge_date=date(2026, 12, 11))
    charge = resolve_charge(holding, _Market({}))
    assert charge.ratio == 0.012
    assert charge.source == "Manual"
    assert charge.as_of == date(2026, 12, 11)


def test_an_implausible_source_figure_is_not_used() -> None:
    assert plausible_ratio(0.002) == 0.002
    assert plausible_ratio(0.20) is None
    assert plausible_ratio(-0.01) is None
    assert expense_ratio_from_info({"annualReportExpenseRatio": 0.0004}) == 0.0004
    nested = {"feesExpensesInvestment": {"annualReportExpenseRatio": {"raw": 0.0009}}}
    assert expense_ratio_from_info(nested) == 0.0009


def test_the_fixture_and_the_example_portfolio_show_both_sources() -> None:
    market = FixtureMarket(ROOT / "examples" / "market")
    etf = market.expense_ratio("NORD.ETF")
    assert etf.ratio == 0.002
    assert etf.source == "Demo data (fictional)"
    assert etf.as_of == date(2026, 12, 11)
    assert market.expense_ratio("POHJOINEN").ratio is None
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    fund = next(item for item in portfolio.holdings if item.ticker == "POHJOINEN")
    assert fund.ongoing_charge_pct == 1.20


def test_the_dashboard_shows_the_yearly_cost_and_a_blank(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    figures = load_dashboard(paths)
    assert figures.fund_total == "Costs about 17.00 EUR a year."
    by_ticker = {row.ticker: row for row in figures.fund_rows}
    assert by_ticker["NORD.ETF"].charge == "0.20%"
    assert by_ticker["NORD.ETF"].annual == "2.00 EUR"
    assert by_ticker["NORD.ETF"].source == "Demo data (fictional)"
    assert by_ticker["POHJOINEN"].charge == "1.20%"
    assert by_ticker["POHJOINEN"].annual == "15.00 EUR"
    assert by_ticker["POHJOINEN"].source == "Manual"
    client = TestClient(create_app(paths))
    page = client.get("/")
    assert "Fund costs" in page.text
    assert "Costs about 17.00 EUR a year." in page.text
    portfolio = load_portfolio(paths.portfolio_path)
    fund = next(item for item in portfolio.holdings if item.ticker == "POHJOINEN")
    fund.ongoing_charge_pct = None
    fund.ongoing_charge_date = None
    save_portfolio(paths.portfolio_path, portfolio)
    blank = load_dashboard(paths)
    row = next(item for item in blank.fund_rows if item.ticker == "POHJOINEN")
    assert row.charge == ""
    assert row.annual == ""
    assert row.source == ""
    assert blank.fund_total == "Costs about 2.00 EUR a year."
    assert "left out of the total" in blank.fund_note


def test_the_holding_form_saves_a_manual_charge(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client = TestClient(create_app(paths))
    token = client.get("/").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    saved = client.post(
        "/holdings/POHJOINEN",
        data={
            "csrf": token,
            "ticker": "POHJOINEN",
            "name": "Pohjoinen Kasvurahasto",
            "shares": "100",
            "currency": "EUR",
            "cost_basis_eur": "1100",
            "account": "arvo-osuustili",
            "instrument": "fund",
            "isin": "FI0000000001",
            "price_eur": "12.50",
            "price_date": "2026-12-11",
            "ongoing_charge_pct": "0.85",
            "ongoing_charge_date": "2026-12-12",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    fund = next(
        item for item in load_portfolio(paths.portfolio_path).holdings if item.ticker == "POHJOINEN"
    )
    assert fund.ongoing_charge_pct == 0.85
    assert fund.ongoing_charge_date == date(2026, 12, 12)


def test_a_refresh_stores_the_charge_and_an_old_file_gains_the_column(tmp_path: Path) -> None:
    path = tmp_path / "prices.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        """
        CREATE TABLE fundamentals (
            ticker TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            trailing_pe REAL,
            dividend_yield REAL,
            market_cap REAL,
            currency TEXT NOT NULL,
            ev_to_ebitda REAL,
            profit_margin REAL,
            revenue_growth REAL,
            debt_to_equity REAL,
            source TEXT NOT NULL,
            as_of TEXT
        )
        """
    )
    db.commit()
    db.close()
    store = PriceStore(path)
    end = date(2026, 12, 17)

    def fetch_bars(symbol: str, start: date, stop: date) -> list[tuple[date, float]]:
        del symbol, start, stop
        return [(end, 10.0)]

    def fetch_info(ticker: str) -> dict[str, object] | None:
        return {
            "shortName": ticker,
            "currency": "EUR",
            "quoteType": "ETF",
            "annualReportExpenseRatio": 0.002,
        }

    refresh_store(
        store,
        ["NORD.ETF"],
        [],
        start=end,
        end=end,
        fetch_bars=fetch_bars,
        fetch_info=fetch_info,
    )
    charge = DiskMarket(store).expense_ratio("NORD.ETF")
    assert charge.ratio == 0.002
    assert charge.source == "Price source"
    assert charge.as_of == end
    assert DiskMarket(store).expense_ratio("MISSING").ratio is None


def test_holdings_from_trades_keep_the_manual_charge() -> None:
    from fi_tax.models import Transaction

    holding = _fund(ongoing_charge_pct=1.20, ongoing_charge_date=date(2026, 12, 11))
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    portfolio.holdings = [holding]
    trade = Transaction.model_validate(
        {
            "trade_date": date(2026, 1, 2),
            "account": "arvo-osuustili",
            "ticker": "POHJOINEN",
            "action": "buy",
            "quantity": "100",
            "unit_price": "11",
            "currency": "EUR",
            "fee": "0",
            "fx_rate_to_eur": "1",
            "instrument": "fund",
        }
    )
    updated = from_transactions(portfolio, [trade])
    assert updated.holdings[0].ongoing_charge_pct == 1.20
    assert updated.holdings[0].ongoing_charge_date == date(2026, 12, 11)


def _paths(tmp_path: Path) -> WebPaths:
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        example_portfolio=ROOT / "examples" / "portfolio.yaml",
        example_transactions=ROOT / "examples" / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return paths
