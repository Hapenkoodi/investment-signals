"""Year-end tax view and the form 9A comparison sheet."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from fi_tax import calculate_taxes
from fi_tax.models import Transaction
from fi_tax.year_end import FORM_9A_SOURCE, build_year_end, form_9a_csv
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def _row(**overrides: object) -> Transaction:
    payload: dict[str, object] = {
        "trade_date": date(2024, 1, 2),
        "account": "arvo-osuustili",
        "ticker": "AAA",
        "action": "buy",
        "quantity": Decimal("10"),
        "unit_price": Decimal("10"),
        "currency": "EUR",
        "fee": Decimal("0"),
        "fx_rate_to_eur": Decimal("1"),
    }
    payload.update(overrides)
    return Transaction.model_validate(payload)


def test_a_gain_and_a_loss_are_separate_lots() -> None:
    report = calculate_taxes(
        [
            _row(quantity=Decimal("60"), unit_price=Decimal("20")),
            _row(ticker="BBB", quantity=Decimal("1"), unit_price=Decimal("10")),
            _row(
                trade_date=date(2026, 6, 1),
                action="sell",
                quantity=Decimal("60"),
                unit_price=Decimal("10"),
            ),
            _row(
                ticker="BBB",
                trade_date=date(2026, 7, 1),
                action="sell",
                quantity=Decimal("1"),
                unit_price=Decimal("30"),
            ),
        ]
    )
    year = build_year_end(report, 2026)
    assert year.proceeds_eur == Decimal("630.00")
    assert year.calculated_gains_eur == Decimal("20.00")
    assert year.calculated_losses_eur == Decimal("600.00")
    assert year.small_disposal_exemption is True
    assert year.losses_nondeductible is False
    assert year.taxable_gains_after_rule_eur == Decimal("0.00")
    assert year.deductible_losses_after_rule_eur == Decimal("600.00")
    assert len(year.lots) == 2
    assert year.lots[0].ticker == "AAA"
    assert year.lots[0].gain_eur == Decimal("-600.00")
    assert year.lots[1].gain_eur == Decimal("20.00")
    text = form_9a_csv(year)
    assert "942" in text
    assert "Arvopapereiden myyntihinnat yhteensä" in text
    assert "630.00" in text
    assert "930" in text and "931" in text
    assert "Luovutusvoitto" in text and "Luovutustappio" in text
    assert FORM_9A_SOURCE.split(".")[0] in text


def test_an_equity_savings_sale_is_not_a_disposal_lot() -> None:
    report = calculate_taxes(
        [
            _row(account="osakesaastotili"),
            _row(
                account="osakesaastotili",
                trade_date=date(2026, 6, 1),
                action="sell",
                quantity=Decimal("10"),
                unit_price=Decimal("12"),
            ),
        ]
    )
    year = build_year_end(report, 2026)
    assert year.lots == ()
    assert year.proceeds_eur == Decimal("0.00")


def test_a_deductible_loss_remains_after_the_loss_year() -> None:
    report = calculate_taxes(
        [
            _row(trade_date=date(2024, 1, 2), quantity=Decimal("100"), unit_price=Decimal("20")),
            _row(
                trade_date=date(2024, 6, 1),
                action="sell",
                quantity=Decimal("100"),
                unit_price=Decimal("10"),
            ),
        ]
    )
    later = build_year_end(report, 2026)
    assert later.remaining_losses
    assert later.remaining_losses[0].origin_year == 2024
    assert later.remaining_losses[0].amount_eur == Decimal("1000.00")


def test_the_tax_page_and_csv_use_the_example_file(tmp_path: Path) -> None:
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
    client = TestClient(create_app(paths))
    page = client.get("/tax?year=2026")
    assert page.status_code == 200
    assert "Year-end tax 2026" in page.text
    assert "Not tax advice" in page.text
    assert "NOKIA.HE" in page.text
    assert "Download form 9A CSV" in page.text
    assert 'href="/tax"' in page.text
    downloaded = client.get("/tax.csv?year=2026")
    assert downloaded.status_code == 200
    assert "text/csv" in downloaded.headers["content-type"]
    assert "942" in downloaded.text
    assert "NOKIA.HE" in downloaded.text
