"""Holdings counted from the trades, and where they differ from the portfolio file."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fi_tax.models import Transaction
from investment_signals.cli import app as cli
from investment_signals.plugins.investing.models import Holding, Portfolio
from investment_signals.plugins.investing.portfolio import save_portfolio
from investment_signals.plugins.investing.positions import (
    from_transactions,
    positions,
    reconcile,
)
from investment_signals.web.app import create_app
from investment_signals.web.ledger import _csv_row
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def _trade(day: str, ticker: str, action: str, qty: str, price: str, fee: str = "0") -> Transaction:
    return Transaction(
        trade_date=date.fromisoformat(day),
        account="arvo-osuustili",
        ticker=ticker,
        action=action,
        quantity=Decimal(qty),
        unit_price=Decimal(price),
        currency="EUR",
        fee=Decimal(fee),
        fx_rate_to_eur=Decimal("1"),
    )


TRADES = [
    _trade("2024-01-02", "AAA", "buy", "10", "10", "1"),
    _trade("2024-06-03", "AAA", "buy", "10", "20", "1"),
    # FIFO sells the first lot, so 10 units at 201 EUR remain.
    _trade("2025-02-03", "AAA", "sell", "10", "30", "1"),
    _trade("2024-03-01", "BBB", "buy", "5", "8"),
    _trade("2025-03-01", "BBB", "sell", "5", "9"),
    _trade("2025-04-01", "CCC", "buy", "3", "100"),
]


def _holding(ticker: str, shares: float, cost: float, currency: str = "EUR") -> Holding:
    return Holding(
        ticker=ticker,
        name=f"{ticker} Oyj",
        shares=shares,
        currency=currency,
        cost_basis_eur=cost,
        account="arvo-osuustili",
        isin=f"FI000000000{ticker[0]}",
    )


def _portfolio() -> Portfolio:
    return Portfolio(
        name="Test",
        base_currency="EUR",
        cash_eur=0,
        holdings=[
            _holding("AAA", 12, 201),  # wrong count
            _holding("BBB", 5, 40),  # sold out in the trades
            _holding("DDD", 7, 70),  # held elsewhere, no trades
        ],
    )


def test_open_lots_give_units_and_cost_per_ticker() -> None:
    found = positions(TRADES)
    assert set(found) == {"AAA", "CCC"}
    assert found["AAA"].shares == Decimal("10")
    assert found["AAA"].cost_eur == Decimal("201.00")
    assert found["AAA"].first_acquired == date(2024, 6, 3)
    assert found["CCC"].shares == Decimal("3")


def test_reconcile_names_every_kind_of_difference() -> None:
    lines = {item.ticker: item.kind for item in reconcile(_portfolio(), TRADES)}
    assert lines == {"AAA": "shares", "BBB": "sold", "CCC": "only_trades", "DDD": "only_portfolio"}
    described = [item.describe() for item in reconcile(_portfolio(), TRADES)]
    assert "AAA: 12 units in the portfolio, 10 in the trades" in described


def test_from_transactions_keeps_how_to_price_and_takes_the_numbers() -> None:
    portfolio = _portfolio()
    portfolio.holdings[0].currency = "USD"
    result = {item.ticker: item for item in from_transactions(portfolio, TRADES).holdings}
    assert set(result) == {"AAA", "CCC", "DDD"}
    assert result["AAA"].shares == 10
    assert result["AAA"].cost_basis_eur == pytest.approx(201)
    assert result["AAA"].currency == "USD"
    assert result["AAA"].isin == "FI000000000A"
    assert result["DDD"].shares == 7
    assert result["CCC"].name == "CCC"
    assert from_transactions(portfolio, []) is portfolio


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


def _write_trades(path: Path, trades: list[Transaction]) -> None:
    import csv

    from fi_tax.io import COLUMNS

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for trade in trades:
            writer.writerow(_csv_row(trade))


def test_holdings_page_lists_differences_and_the_setting_switches_the_source(
    tmp_path: Path,
) -> None:
    paths = _paths(tmp_path)
    pohjola = next(
        item for item in _load(paths.portfolio_path).holdings if item.ticker == "PTEL.EX"
    )
    trades = [_trade("2024-01-02", "PTEL.EX", "buy", str(int(pohjola.shares) - 500), "3")]
    _write_trades(paths.transactions_path, trades)
    client = TestClient(create_app(paths))
    page = client.get("/holdings").text
    assert "The trades and this file disagree on" in page
    assert "no trades for it" not in page
    assert f"PTEL.EX: {pohjola.shares:g} units in the portfolio" in page
    assert "Turn on Holdings from transactions" in page

    from investment_signals.web.snapshot import load_dashboard

    before = {row.ticker: row for row in load_dashboard(paths).rows}
    paths.settings_path.write_text("holdings_from_transactions: true\n", encoding="utf-8")
    after = {row.ticker: row for row in load_dashboard(paths).rows}
    assert "PTEL.EX" in before and "PTEL.EX" in after
    assert after["PTEL.EX"].shares != before["PTEL.EX"].shares
    assert "dashboard and briefs use the trades" in client.get("/holdings").text


def _load(path: Path) -> Portfolio:
    from investment_signals.plugins.investing.portfolio import load_portfolio

    return load_portfolio(path)


def test_cli_reconcile_exits_two_on_a_difference(tmp_path: Path) -> None:
    portfolio = tmp_path / "portfolio.yaml"
    transactions = tmp_path / "transactions.csv"
    save_portfolio(portfolio, _portfolio())
    _write_trades(transactions, TRADES)
    runner = CliRunner()
    args = ["reconcile", "--portfolio", str(portfolio), "--transactions", str(transactions)]
    result = runner.invoke(cli, args)
    assert result.exit_code == 2
    assert "BBB: 5 units in the portfolio, all sold in the trades" in result.stdout
    agreeing = Portfolio(
        name="Ok",
        base_currency="EUR",
        cash_eur=0,
        holdings=[_holding("AAA", 10, 201), _holding("CCC", 3, 300)],
    )
    save_portfolio(portfolio, agreeing)
    assert runner.invoke(cli, args).stdout.strip() == "The portfolio and the trades agree."
