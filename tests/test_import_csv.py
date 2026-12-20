"""Broker CSV import uses fictional files and the documented columns."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fi_tax import load_transactions
from investment_signals.plugins.investing.imports import BrokerImportError, import_broker_file
from investment_signals.plugins.investing.portfolio import load_portfolio
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths

ROOT = Path(__file__).resolve().parents[1]


def test_nordnet_and_op_samples_update_holdings_and_transactions(tmp_path: Path) -> None:
    portfolio = tmp_path / "portfolio.yaml"
    transactions = tmp_path / "transactions.csv"
    nordnet = import_broker_file(
        "nordnet",
        ROOT / "examples" / "imports" / "nordnet.csv",
        portfolio,
        transactions,
    )
    assert nordnet.imported == 3
    assert nordnet.skipped == ("row 5: Deposit",)
    loaded = load_portfolio(portfolio)
    pohjola = loaded.holdings[0]
    assert pohjola.ticker == "PTEL.EX"
    assert pohjola.shares == 30
    assert pohjola.cost_basis_eur == pytest.approx(145.2)
    op = import_broker_file("op", ROOT / "examples" / "imports" / "op.csv", portfolio, transactions)
    assert op.imported == 2
    names = {item.ticker: item for item in load_portfolio(portfolio).holdings}
    assert names["AURA.EX"].shares == 10
    assert round(names["AURA.EX"].cost_basis_eur, 2) == 142.90
    actions = [trade.action for trade in load_transactions(transactions)]
    assert actions == ["buy", "sell", "dividend", "buy", "dividend"]


def test_a_header_that_does_not_match_names_the_assumed_columns(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(BrokerImportError, match="Assumed columns"):
        import_broker_file("nordnet", bad, tmp_path / "p.yaml", tmp_path / "t.csv")


def test_the_transactions_page_imports_the_nordnet_sample(tmp_path: Path) -> None:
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
    client = TestClient(create_app(paths))
    home = client.get("/transactions")
    token = home.text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
    sample = (ROOT / "examples" / "imports" / "nordnet.csv").read_bytes()
    preview = client.post(
        "/transactions/import",
        data={"source": "nordnet", "csrf": token},
        files={"file": ("nordnet.csv", sample, "text/csv")},
    )
    assert preview.status_code == 200
    assert "Nothing is saved yet." in preview.text
    assert "PTEL.EX" in preview.text
    assert not (tmp_path / "transactions.csv").exists()
    pending = preview.text.split('name="pending" value="', 1)[1].split('"', 1)[0]
    response = client.post(
        "/import/confirm",
        data={"csrf": token, "pending": pending},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Imported 3 transactions." in response.text
    assert "PTEL.EX" in response.text
