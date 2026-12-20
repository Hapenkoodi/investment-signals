"""Twelve-month dividend estimates, before and after the Finnish tax share."""

import sqlite3
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from investment_signals.plugins.investing.dividends import (
    DividendQuote,
    dividend_forecast,
    dividend_rate_from_info,
    forecast_row,
    plausible_dividend,
    resolve_quote,
)
from investment_signals.plugins.investing.market import FixtureMarket
from investment_signals.plugins.investing.models import Holding
from investment_signals.plugins.investing.portfolio import load_portfolio, save_portfolio
from investment_signals.plugins.investing.price_store import DiskMarket, PriceStore, refresh_store
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.snapshot import load_dashboard

ROOT = Path(__file__).resolve().parents[1]


def _stock(**overrides: object) -> Holding:
    values: dict[str, object] = {
        "ticker": "PTEL.EX",
        "name": "Pohjola Telecom",
        "shares": 2000,
        "currency": "EUR",
        "cost_basis_eur": 7000,
        "account": "arvo-osuustili",
    }
    values.update(overrides)
    return Holding(**values)  # type: ignore[arg-type]


class _Market:
    def __init__(self, quotes: dict[str, DividendQuote]) -> None:
        self._quotes = quotes

    def dividend_rate(self, ticker: str) -> DividendQuote:
        return self._quotes.get(ticker, DividendQuote(None, "", None))


def test_a_listed_share_uses_the_85_percent_taxable_share() -> None:
    holding = _stock()
    quote = DividendQuote(0.14, "Price source", date(2026, 12, 11))
    row = forecast_row(holding, quote, 1.0)
    assert row.gross_eur == 280.0
    assert row.taxable_eur == 238.0
    assert row.after_tax_eur == 208.6
    assert row.rule == "85%"


def test_an_etf_distribution_is_fully_taxable() -> None:
    holding = _stock(ticker="NORD.ETF", name="Nordic Equity ETF", shares=20, instrument="etf")
    quote = DividendQuote(1.20, "Price source", date(2026, 12, 11))
    row = forecast_row(holding, quote, 1.0)
    assert row.gross_eur == 24.0
    assert row.taxable_eur == 24.0
    assert row.after_tax_eur == 16.8
    assert row.rule == "100%"


def test_an_equity_savings_account_defers_the_tax() -> None:
    holding = _stock(account="osakesaastotili")
    quote = DividendQuote(0.14, "Price source", date(2026, 12, 11))
    row = forecast_row(holding, quote, 1.0)
    assert row.gross_eur == 280.0
    assert row.taxable_eur == 0.0
    assert row.after_tax_eur == 280.0
    assert row.rule == "Equity savings account"


def test_a_foreign_dividend_uses_the_euro_rate() -> None:
    holding = _stock(ticker="ATLS.EX", name="Atlas Devices", shares=10, currency="USD")
    quote = DividendQuote(1.0, "Price source", date(2026, 12, 11))
    row = forecast_row(holding, quote, 0.9)
    assert row.gross_eur == 9.0
    assert row.after_tax_eur == 6.70


def test_the_price_source_wins_over_a_manual_dividend() -> None:
    holding = _stock(annual_dividend=9.0, dividend_date=date(2026, 1, 1))
    market = _Market({"PTEL.EX": DividendQuote(0.14, "Price source", date(2026, 12, 11))})
    quote = resolve_quote(holding, market)
    assert quote.per_share == 0.14
    assert quote.source == "Price source"


def test_a_missing_dividend_stays_blank_and_is_left_out_of_the_total() -> None:
    known = _stock()
    unknown = _stock(ticker="AURA.EX", name="Aurora Energia", shares=200)
    forecast = dividend_forecast(
        [known, unknown],
        {"PTEL.EX": 1.0, "AURA.EX": 1.0},
        _Market({"PTEL.EX": DividendQuote(0.14, "Price source", date(2026, 12, 11))}),
    )
    assert forecast.rows[1].gross_eur is None
    assert forecast.rows[1].after_tax_eur is None
    assert forecast.gross_eur == 280.0
    assert forecast.after_tax_eur == 208.6
    assert forecast.missing == 1


def test_a_manual_dividend_is_used_when_the_source_has_none() -> None:
    holding = _stock(
        ticker="POHJOINEN",
        name="Pohjoinen Kasvurahasto",
        shares=100,
        instrument="fund",
        annual_dividend=0.40,
        dividend_date=date(2026, 12, 11),
    )
    quote = resolve_quote(holding, _Market({}))
    assert quote.per_share == 0.40
    assert quote.source == "Manual"
    row = forecast_row(holding, quote, 1.0)
    assert row.gross_eur == 40.0
    assert row.rule == "100%"
    assert row.after_tax_eur == 28.0


def test_yahoo_dividend_fields_prefer_the_forward_rate() -> None:
    assert dividend_rate_from_info({"dividendRate": 1.5, "trailingAnnualDividendRate": 1.2}) == 1.5
    assert dividend_rate_from_info({"trailingAnnualDividendRate": 1.2}) == 1.2
    assert dividend_rate_from_info({}) is None
    assert plausible_dividend(-1) is None
    assert plausible_dividend(True) is None


def test_the_example_fixture_has_a_dividend_rate() -> None:
    market = FixtureMarket(ROOT / "examples" / "market")
    quote = market.dividend_rate("PTEL.EX")
    assert quote.per_share == 0.14
    assert quote.source == "Demo data (fictional)"
    assert quote.as_of == date(2026, 12, 11)
    assert market.dividend_rate("POHJOINEN").per_share is None


def test_an_old_price_file_gains_the_dividend_column(tmp_path: Path) -> None:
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
        return {"shortName": ticker, "currency": "EUR", "dividendRate": 0.14}

    refresh_store(
        store,
        ["PTEL.EX"],
        [],
        start=end,
        end=end,
        fetch_bars=fetch_bars,
        fetch_info=fetch_info,
    )
    quote = DiskMarket(store).dividend_rate("PTEL.EX")
    assert quote.per_share == 0.14
    assert quote.source == "Price source"
    assert quote.as_of == end


def test_the_dashboard_marks_the_dividend_forecast_as_an_estimate(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    figures = load_dashboard(paths)
    assert figures.dividend_rows
    assert figures.dividend_total.startswith("Estimate:")
    pohjola = next(row for row in figures.dividend_rows if row.ticker == "PTEL.EX")
    assert pohjola.gross == "280.00 EUR"
    assert pohjola.rule == "85%"
    assert pohjola.after_tax == "208.60 EUR"
    assert pohjola.source == "Demo data (fictional)"
    fund = next(row for row in figures.dividend_rows if row.ticker == "POHJOINEN")
    assert fund.source == "Manual"
    client = TestClient(create_app(paths))
    page = client.get("/")
    assert page.status_code == 200
    assert "Dividend forecast" in page.text
    assert "Estimate:" in page.text
    assert "208.60 EUR" in page.text


def test_a_manual_dividend_round_trips_through_the_portfolio_file(tmp_path: Path) -> None:
    portfolio = load_portfolio(ROOT / "examples" / "portfolio.yaml")
    fund = next(item for item in portfolio.holdings if item.ticker == "POHJOINEN")
    assert fund.annual_dividend == 0.40
    assert fund.dividend_date == date(2026, 12, 11)
    path = tmp_path / "portfolio.yaml"
    save_portfolio(path, portfolio)
    again = load_portfolio(path)
    saved = next(item for item in again.holdings if item.ticker == "POHJOINEN")
    assert saved.annual_dividend == 0.40
    assert saved.dividend_date == date(2026, 12, 11)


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
