"""Nordnet Finland's own export: UTF-16, tabs, Finnish headers, decimal commas.

``examples/imports/nordnet_fi_export.csv`` is fictional and uses the same 30
columns as the real file.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fi_tax import calculate_taxes, load_transactions
from investment_signals.cli import app
from investment_signals.plugins.investing.imports import (
    BrokerImportError,
    import_nordnet_export,
)
from investment_signals.plugins.investing.nordnet_export import (
    NordnetExportError,
    is_nordnet_export,
    read_nordnet_export,
    transfer_days,
)

ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "examples" / "imports" / "nordnet_fi_export.csv"
RUNNER = CliRunner()


def _raw() -> bytes:
    return EXPORT.read_bytes()


def test_the_export_is_recognised_and_other_files_are_not() -> None:
    assert is_nordnet_export(_raw())
    assert not is_nordnet_export((ROOT / "examples" / "imports" / "nordnet.csv").read_bytes())
    with pytest.raises(NordnetExportError):
        read_nordnet_export(b"Id,Kirjauspaiva\n1,2020-01-01\n")


def test_rows_become_euro_trades_keyed_by_ticker_or_isin() -> None:
    result = read_nordnet_export(_raw(), tickers={"US0000000002": "EXMP"})
    by_ticker = {(item.ticker, item.action): item for item in result.transactions}
    foreign = by_ticker[("EXMP", "buy")]
    # 10 x 50.00 USD x 0.90 EUR/USD = 450.00 EUR, plus a 10.00 EUR fee.
    assert foreign.currency == "EUR"
    assert foreign.unit_price == Decimal("45")
    assert foreign.fee == Decimal("10")
    sale = [item for item in result.transactions if item.action == "sell"][-1]
    assert sale.ticker == "FI0000000001"
    assert sale.unit_price == Decimal("20")
    assert result.skipped == {"ENNAKKOPIDÄTYS": 1, "TALLETUS": 1}


def test_foreign_tax_joins_its_dividend_and_interest_tax_is_skipped() -> None:
    result = read_nordnet_export(_raw(), tickers={"US0000000002": "EXMP"})
    dividends = {item.ticker: item for item in result.transactions if item.action == "dividend"}
    assert dividends["EXMP"].gross_amount == Decimal("4.50")
    assert dividends["EXMP"].withholding_tax == Decimal("0.68")
    # Finnish preliminary withholding is not foreign tax.
    assert dividends["FI0000000001"].withholding_tax == 0
    assert not [note for note in result.notes if "Foreign tax" in note]


def test_a_fund_conversion_moves_earlier_lots_with_their_cost() -> None:
    result = read_nordnet_export(_raw())
    buys = [item for item in result.transactions if item.ticker == "NO0000000004"]
    assert len(buys) == 1
    assert buys[0].quantity == Decimal("8")
    assert buys[0].unit_price == Decimal("25")
    assert buys[0].instrument == "fund"
    assert result.quantities["NO0000000004"] == Decimal("8")
    assert result.names["NO0000000004"] == "Uusi Rahasto C"
    assert "NO0000000003" not in result.quantities


def test_a_transfer_uses_the_given_price_or_an_unknown_cost() -> None:
    day = date(2023, 3, 1)
    assert transfer_days(_raw()) == [("FI0000000001", day)]
    priced = read_nordnet_export(_raw(), transfer_prices={("FI0000000001", day): Decimal("12.5")})
    transfer = next(item for item in priced.transactions if item.trade_date == day)
    assert transfer.unit_price == Decimal("12.5")
    unpriced = read_nordnet_export(_raw())
    assert next(item for item in unpriced.transactions if item.trade_date == day).unit_price == 0
    assert any("has no cost" in note for note in unpriced.notes)


def test_a_sale_before_the_export_gets_a_zero_cost_lot_and_the_tax_runs() -> None:
    result = read_nordnet_export(_raw())
    inherited = [item for item in result.transactions if item.ticker == "FI0000000005"]
    assert [(item.action, item.trade_date) for item in inherited] == [
        ("buy", date(2020, 1, 10)),
        ("sell", date(2024, 7, 3)),
    ]
    assert any("bought before this export" in note for note in result.notes)
    report = calculate_taxes(result.transactions)
    assert len(report.sales) == 2
    assert result.quantities["FI0000000001"] == Decimal("120")


def test_import_replaces_the_transactions_file_only_when_asked(tmp_path: Path) -> None:
    portfolio = tmp_path / "portfolio.yaml"
    portfolio.write_text(
        "name: Test\nbase_currency: EUR\ncash_eur: 0\nholdings:\n"
        "- ticker: EXMP\n  name: Example Corp\n  shares: 10\n  currency: USD\n"
        "  cost_basis_eur: 460\n  account: arvo-osuustili\n  isin: US0000000002\n",
        encoding="utf-8",
    )
    transactions = tmp_path / "transactions.csv"
    first = import_nordnet_export(_raw(), portfolio, transactions, replace=False)
    assert first.imported == len(load_transactions(transactions))
    assert first.mismatches == []
    assert any(line.startswith("FI0000000001") for line in first.unmapped)
    with pytest.raises(BrokerImportError, match="--replace"):
        import_nordnet_export(_raw(), portfolio, transactions, replace=False)
    again = import_nordnet_export(_raw(), portfolio, transactions, replace=True)
    assert len(load_transactions(transactions)) == again.imported


def test_cli_reads_the_native_export(tmp_path: Path) -> None:
    portfolio = tmp_path / "portfolio.yaml"
    transactions = tmp_path / "transactions.csv"
    result = RUNNER.invoke(
        app,
        [
            "import-csv",
            "--source",
            "nordnet",
            "--file",
            str(EXPORT),
            "--portfolio",
            str(portfolio),
            "--transactions",
            str(transactions),
        ],
    )
    assert result.exit_code == 0, result.stderr
    assert "imported=" in result.stdout
    assert "no holding with this ISIN" in result.stdout
    assert transactions.exists()
