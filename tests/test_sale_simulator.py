"""The sale simulator: worked examples from vero.fi, the limits, and the page.

The vero.fi examples are from "Arvopaperien luovutusten verotus":
https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fi_tax import simulate_sale
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.simulate import SaleSimulation
from investment_signals.mcp_tools import ToolError, call_tool
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.sale_page import load_sale_page
from investment_signals.web.tax_page import load_tax_year

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 22)
BOOK = "arvo-osuustili"


def _row(**overrides: object) -> Transaction:
    payload: dict[str, object] = {
        "trade_date": date(2024, 1, 2),
        "account": BOOK,
        "ticker": "AAA",
        "action": "buy",
        "quantity": Decimal("1"),
        "unit_price": Decimal("10"),
        "currency": "EUR",
        "fee": Decimal("0"),
        "fx_rate_to_eur": Decimal("1"),
    }
    payload.update(overrides)
    return Transaction.model_validate(payload)


def _sell(
    trades: list[Transaction], quantity: str, price: str, on: date = TODAY, **more: object
) -> SaleSimulation:
    options: dict[str, object] = {"account": BOOK, "ticker": "AAA", **more}
    return simulate_sale(
        trades,
        quantity=Decimal(quantity),
        unit_price_eur=Decimal(price),
        sold_on=on,
        **options,  # type: ignore[arg-type]
    )


def test_vero_example_3_two_lots_gain_and_loss_in_one_sale() -> None:
    trades = [
        _row(trade_date=date(2015, 3, 2), quantity=Decimal("200"), unit_price=Decimal("30")),
        _row(trade_date=date(2016, 3, 1), quantity=Decimal("800"), unit_price=Decimal("12.5")),
    ]
    result = _sell(trades, "1000", "20", date(2017, 5, 2))
    assert [lot.gain_eur for lot in result.lots] == [Decimal("-2000.00"), Decimal("6000.00")]
    assert [lot.method for lot in result.lots] == ["actual", "actual"]
    assert result.gain_eur == Decimal("4000.00")
    assert result.tax_change_eur == Decimal("1200.00")


@pytest.mark.parametrize(
    ("fund_cost", "deductible"),
    [("500", False), ("750", True)],
)
def test_vero_example_4_both_sides_of_the_small_sales_limit(
    fund_cost: str, deductible: bool
) -> None:
    trades = [
        _row(trade_date=date(2014, 1, 2), unit_price=Decimal("300")),
        _row(trade_date=date(2014, 1, 2), ticker="FUND-C", unit_price=Decimal(fund_cost)),
        _row(trade_date=date(2016, 2, 1), action="sell", unit_price=Decimal("500")),
    ]
    result = _sell(trades, "1", "400", date(2016, 6, 1), ticker="FUND-C")
    assert result.after.proceeds_eur == Decimal("900.00")
    assert result.after.headroom_eur == Decimal("100.00")
    assert result.after.gains_exempt is True
    assert result.after.losses_nondeductible is not deductible
    assert result.after.losses_left_eur == Decimal("350.00" if deductible else "0.00")
    assert result.tax_change_eur == Decimal("0.00")


@pytest.mark.parametrize(
    ("bought", "rate", "deemed", "method", "gain"),
    [
        (date(1994, 5, 2), "0.40", "1000.00", "deemed", "1500.00"),  # example 6
        (date(2011, 5, 2), "0.20", "500.00", "actual", "1795.53"),  # example 7
    ],
)
def test_vero_examples_6_and_7_deemed_or_actual_cost(
    bought: date, rate: str, deemed: str, method: str, gain: str
) -> None:
    trades = [_row(trade_date=bought, quantity=Decimal("1000"), unit_price=Decimal("0.67947"))]
    result = _sell(trades, "1000", "2.50", date(2016, 6, 1), fee_eur=Decimal("25"))
    lot = result.lots[0]
    assert lot.actual_deduction_eur == Decimal("704.47")
    assert lot.gain_actual_eur == Decimal("1795.53")
    assert (lot.deemed_rate, lot.deemed_deduction_eur) == (Decimal(rate), Decimal(deemed))
    assert lot.gain_deemed_eur == Decimal("2500.00") - Decimal(deemed)
    assert (lot.method, lot.gain_eur) == (method, Decimal(gain))


def test_the_deemed_rate_changes_on_the_ten_year_day() -> None:
    trades = [_row(trade_date=date(2017, 1, 10), quantity=Decimal("10"), unit_price=Decimal("1"))]
    day_before = _sell(trades, "10", "500", date(2027, 1, 9))
    on_the_day = _sell(trades, "10", "500", date(2027, 1, 10))
    assert (day_before.lots[0].long_holding, on_the_day.lots[0].long_holding) == (False, True)
    assert day_before.tax_change_eur == Decimal("1200.00")
    assert on_the_day.tax_change_eur == Decimal("900.00")


def test_crossing_the_limit_also_taxes_the_earlier_gain() -> None:
    trades = [
        _row(quantity=Decimal("10"), unit_price=Decimal("70")),
        _row(ticker="BBB", quantity=Decimal("10"), unit_price=Decimal("15")),
        _row(
            trade_date=date(2026, 3, 2),
            action="sell",
            quantity=Decimal("10"),
            unit_price=Decimal("90"),
        ),
    ]
    inside = _sell(trades, "5", "20", ticker="BBB")
    assert inside.after.proceeds_eur == Decimal("1000.00")
    assert inside.after.gains_exempt is True
    assert inside.tax_change_eur == Decimal("0.00")
    over = _sell(trades, "10", "20", ticker="BBB")
    assert over.gain_eur == Decimal("50.00")
    # 30 percent of the new 50 euros and of the earlier, until now exempt, 200.
    assert over.tax_change_eur == Decimal("75.00")
    assert (over.before.headroom_eur, over.after.headroom_eur) == (Decimal("100"), Decimal("0"))


def test_an_earlier_sale_on_the_same_day_is_not_mistaken_for_the_simulated_one() -> None:
    trades = [
        _row(quantity=Decimal("10"), unit_price=Decimal("100")),
        _row(trade_date=TODAY, action="sell", quantity=Decimal("4"), unit_price=Decimal("300")),
    ]
    result = _sell(trades, "6", "200")
    assert result.proceeds_eur == Decimal("1200.00")
    assert result.gain_eur == Decimal("600.00")
    assert result.before.proceeds_eur == Decimal("1200.00")
    assert result.tax_change_eur == Decimal("180.00")


def test_a_gain_over_the_bracket_uses_34_percent() -> None:
    trades = [_row(quantity=Decimal("100"), unit_price=Decimal("600"))]
    result = _sell(trades, "100", "1000")
    assert result.gain_eur == Decimal("40000.00")
    assert result.tax_change_eur == Decimal("12400.00")
    assert result.left_after_tax_eur == Decimal("87600.00")


def test_a_loss_goes_to_gains_first_and_then_to_dividends() -> None:
    trades = [
        _row(quantity=Decimal("10"), unit_price=Decimal("300")),
        _row(ticker="BBB", quantity=Decimal("10"), unit_price=Decimal("120")),
        _row(
            ticker="BBB",
            trade_date=date(2026, 3, 2),
            action="sell",
            quantity=Decimal("10"),
            unit_price=Decimal("150"),
        ),
        _row(
            ticker="BBB",
            trade_date=date(2026, 4, 1),
            action="dividend",
            quantity=Decimal("0"),
            unit_price=None,
            gross_amount=Decimal("1000"),
        ),
    ]
    part = _sell(trades, "5", "200")
    assert part.gain_eur == Decimal("-500.00")
    assert part.after.losses_on_gains_eur == Decimal("300.00")
    assert part.after.losses_on_other_income_eur == Decimal("200.00")
    assert part.after.losses_left_eur == Decimal("0.00")
    assert part.tax_change_eur == Decimal("-150.00")
    everything = _sell(trades, "10", "100")
    assert everything.after.losses_on_other_income_eur == Decimal("850.00")
    assert everything.after.losses_left_eur == Decimal("850.00")
    assert everything.after.tax_eur == Decimal("0.00")


def test_a_loss_in_its_last_year_is_not_left_for_later() -> None:
    trades = [
        _row(trade_date=date(2020, 1, 2), quantity=Decimal("10"), unit_price=Decimal("300")),
        _row(
            trade_date=date(2021, 1, 4),
            action="sell",
            quantity=Decimal("10"),
            unit_price=Decimal("200"),
        ),
        _row(ticker="BBB", quantity=Decimal("10"), unit_price=Decimal("120")),
    ]
    result = _sell(trades, "10", "150", ticker="BBB")
    assert result.after.losses_on_gains_eur == Decimal("300.00")
    assert result.after.losses_left_eur == Decimal("0.00")
    assert result.before.losses_left_eur == Decimal("0.00")
    assert result.tax_change_eur == Decimal("0.00")


def test_an_equity_savings_sale_is_not_taxed() -> None:
    account = "osakesaastotili"
    trades = [_row(account=account, quantity=Decimal("100"), unit_price=Decimal("10"))]
    result = _sell(trades, "100", "50", account=account)
    assert result.inside_equity_savings_account is True
    assert result.tax_change_eur == Decimal("0.00")
    assert result.after.headroom_eur == Decimal("1000.00")


def test_a_simulation_leaves_the_transactions_alone_and_rejects_bad_input() -> None:
    trades = [_row(quantity=Decimal("10"))]
    _sell(trades, "4", "20")
    assert len(trades) == 1
    assert trades[0].quantity == Decimal("10")
    with pytest.raises(TaxInputError, match="cover 10 units of AAA"):
        _sell(trades, "11", "20")
    with pytest.raises(TaxInputError, match="cover 0 units"):
        _sell(trades, "1", "20", account="another account")
    for quantity in ("0", "-1", "NaN", "Infinity"):
        with pytest.raises(TaxInputError):
            _sell(trades, quantity, "20")


def test_the_page_prices_the_example_and_saves_nothing(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    before = {item: item.read_bytes() for item in tmp_path.iterdir() if item.is_file()}
    form = {"holding": f"{BOOK}|NORD.ETF", "quantity": "10", "fee": "5"}
    view = load_sale_page(paths, form, today=TODAY)
    assert view.error == ""
    assert view.result is not None
    # 10 units at 50.00 cost 45.00 each. The fee leaves a 45 euro gain.
    assert view.result.gain == "+45.00 EUR"
    assert view.result.lots[0].actual_cost == "455.00 EUR"
    assert view.result.lots[0].deemed_cost == "100.00 EUR (20%)"
    assert view.result.tax_change == "+13.50 EUR"
    assert view.result.left == "481.50 EUR"
    assert "PTEL.EX" in view.uncovered
    with TestClient(create_app(paths)) as client:
        page = client.get("/tax/simulate", params={**form, "date": date.today().isoformat()})
        assert page.status_code == 200
        assert "Lots, oldest first" in page.text
        assert "Nothing is saved" in page.text
        assert 'href="/tax/simulate"' in client.get("/tax").text
    assert {item: item.read_bytes() for item in before} == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"quantity": "21"}, "The transactions cover 20 units"),
        ({"quantity": "abc"}, "Quantity must be a number"),
        ({"quantity": "NaN"}, "Quantity is out of range"),
        ({"quantity": ""}, "Enter a quantity"),
        ({"price": "-1"}, "Price and fee cannot be negative"),
        ({"date": "2025-01-01"}, "Choose a date from 2026-12-22 to 2027-12-31"),
        ({"date": "soon"}, "Enter the date as"),
        ({"holding": "x|<script>"}, "Choose a holding"),
    ],
)
def test_the_page_explains_a_bad_form(tmp_path: Path, change: dict[str, str], message: str) -> None:
    form = {"holding": f"{BOOK}|NORD.ETF", "quantity": "10", **change}
    view = load_sale_page(_paths(tmp_path), form, today=TODAY)
    assert view.result is None
    assert view.error.startswith(message)


def test_a_holding_without_a_saved_price_needs_one(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    with paths.transactions_path.open("a", encoding="utf-8") as handle:
        handle.write(f"2026-01-05,{BOOK},NOPRICE.EX,buy,10,5,,EUR,0,1,0,,,,,\n")
    form = {"holding": f"{BOOK}|NOPRICE.EX", "quantity": "10"}
    view = load_sale_page(paths, form, today=TODAY)
    assert view.result is None
    assert view.error == "There is no saved price for NOPRICE.EX, so enter one."
    priced = load_sale_page(paths, {**form, "price": "6"}, today=TODAY)
    assert priced.result is not None
    assert priced.result.gain == "+10.00 EUR"
    assert "the price you entered" in priced.result.price_line


def test_next_year_starts_with_a_fresh_limit(tmp_path: Path) -> None:
    form = {"holding": f"{BOOK}|NORD.ETF", "quantity": "20", "date": "2027-01-04"}
    view = load_sale_page(_paths(tmp_path), form, today=TODAY)
    assert view.result is not None
    assert view.result.tax_change == "0.00 EUR"
    assert "at or below 1,000 EUR" in view.result.limit_text
    assert "2026 tax rules are used for 2027" in view.result.note


def test_the_page_without_purchases_says_what_to_do(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    header = paths.transactions_path.read_text(encoding="utf-8").splitlines()[0]
    paths.transactions_path.write_text(header + "\n", encoding="utf-8")
    with TestClient(create_app(paths)) as client:
        page = client.get("/tax/simulate")
    assert page.status_code == 200
    assert "No purchases to sell from" in page.text


def test_the_mcp_preview_gives_the_same_figures(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    form = {"holding": f"{BOOK}|NORD.ETF", "quantity": "10", "fee": "5"}
    view = load_sale_page(paths, form)
    preview = call_tool("sale_preview", {"ticker": "NORD.ETF", "quantity": 10, "fee_eur": 5}, paths)
    assert view.result is not None
    assert f"{preview['gain_eur']} EUR" == view.result.gain.lstrip("+")
    assert f"{preview['tax_change_eur']} EUR" == view.result.tax_change.lstrip("+")
    assert preview["lots"][0]["deemed_cost_eur"] == "100.00"
    for bad in ({"quantity": "NaN"}, {"quantity": None}, {"quantity": 1, "account": "other"}):
        with pytest.raises(ToolError):
            call_tool("sale_preview", {"ticker": "NORD.ETF", **bad}, paths)


def test_the_tax_page_keeps_the_zeros_of_a_whole_quantity(tmp_path: Path) -> None:
    lots = load_tax_year(_paths(tmp_path), 2026, today=TODAY).lots
    assert [row.quantity for row in lots if row.ticker == "PTEL.EX"] == ["100", "50"]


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
