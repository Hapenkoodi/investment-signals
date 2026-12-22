"""Sale suggestions: checked against the tax calculation itself, and the page."""

from datetime import date
from decimal import Decimal
from itertools import product
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fi_tax import calculate_taxes, simulate_sale, suggest_sales
from fi_tax.models import Transaction
from fi_tax.suggest import SaleSuggestions
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, ensure_demo_files
from investment_signals.web.suggest_page import load_suggest_page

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


def _suggest(trades: list[Transaction], fee: str = "0", **prices: str) -> SaleSuggestions:
    return suggest_sales(
        trades,
        prices={ticker: Decimal(price) for ticker, price in prices.items()},
        sold_on=TODAY,
        fee_eur=Decimal(fee),
    )


def _tax(trades: list[Transaction]) -> Decimal:
    years = calculate_taxes(trades).years
    return next((item.tax_after_credit_eur for item in years if item.year == TODAY.year), Decimal())


def _gain_and_proceeds(trades: list[Transaction]) -> tuple[Decimal, Decimal]:
    sales = [item for item in calculate_taxes(trades).sales if item.sold_on == TODAY]
    return (
        sum((item.calculated_gain_eur for item in sales), Decimal()),
        sum((item.proceeds_eur for item in sales), Decimal()),
    )


def _made(trades: list[Transaction], plan: SaleSuggestions) -> list[Transaction]:
    return trades + [
        _row(
            trade_date=TODAY,
            ticker=item.ticker,
            action="sell",
            quantity=item.quantity,
            unit_price=item.unit_price_eur,
        )
        for item in plan.tax_free
    ]


@pytest.mark.parametrize(
    ("bought", "saved"), [(date(2024, 1, 2), "240.00"), (date(2010, 1, 4), "180.00")]
)
def test_the_most_a_full_limit_can_save(bought: date, saved: str) -> None:
    """The deemed cost caps the gain at 80 percent of the price, or 60 after ten years."""

    trades = [_row(trade_date=bought, quantity=Decimal("50"), unit_price=Decimal("1"))]
    (sale,) = _suggest(trades, AAA="100").tax_free
    assert (sale.quantity, sale.proceeds_eur) == (Decimal("10"), Decimal("1000.00"))
    assert sale.tax_saved_eur == Decimal(saved)


@pytest.mark.parametrize("fee", ["0", "4"])
def test_the_tax_free_plan_is_the_best_of_all_single_sales_and_pairs(fee: str) -> None:
    held = {
        "AAA": (Decimal("2"), Decimal("150"), Decimal("310")),
        "BBB": (Decimal("9"), Decimal("60"), Decimal("95")),
        "CCC": (Decimal("4"), Decimal("200"), Decimal("170")),
    }
    trades = [
        _row(ticker=ticker, quantity=quantity, unit_price=cost)
        for ticker, (quantity, cost, _) in held.items()
    ]
    # A second, dearer lot of AAA, so that FIFO matters.
    trades.append(
        _row(trade_date=date(2025, 1, 2), quantity=Decimal("3"), unit_price=Decimal("280"))
    )
    plan = _suggest(trades, fee, **{ticker: str(row[2]) for ticker, row in held.items()})

    best = Decimal()
    for counts in product(range(4), range(10), range(5)):
        chosen = [(ticker, count) for ticker, count in zip(held, counts, strict=True) if count]
        if not chosen or len(chosen) > 2:
            continue
        sells = [
            _row(
                trade_date=TODAY,
                ticker=ticker,
                action="sell",
                quantity=Decimal(count),
                unit_price=held[ticker][2],
                fee=Decimal(fee),
            )
            for ticker, count in chosen
        ]
        gain, proceeds = _gain_and_proceeds(trades + sells)
        if proceeds <= 1000:
            best = max(best, gain * Decimal("0.3") - 2 * Decimal(fee) * len(chosen))
    found = sum((item.saved_after_fees_eur for item in plan.tax_free), Decimal())
    assert len(plan.tax_free) == 2
    assert abs(found - best) <= Decimal("0.02")


def test_the_tax_free_plan_leaves_the_tax_as_it_is_and_uses_only_the_room_left() -> None:
    trades = [
        _row(quantity=Decimal("100")),
        _row(ticker="BBB", quantity=Decimal("10"), unit_price=Decimal("20")),
        _row(
            trade_date=date(2026, 3, 2),
            ticker="BBB",
            action="sell",
            quantity=Decimal("10"),
            unit_price=Decimal("40"),
        ),
        _row(
            trade_date=date(2026, 4, 1),
            action="dividend",
            quantity=Decimal("0"),
            unit_price=None,
            gross_amount=Decimal("100"),
        ),
    ]
    plan = _suggest(trades, AAA="25")
    assert plan.headroom_eur == Decimal("600.00")
    assert [item.quantity for item in plan.tax_free] == [Decimal("24")]
    assert _tax(_made(trades, plan)) == _tax(trades) == plan.tax_eur > 0


def test_a_fee_larger_than_the_benefit_leaves_no_suggestion() -> None:
    trades = [_row(quantity=Decimal("10"), unit_price=Decimal("90"))]
    (sale,) = _suggest(trades, "5", AAA="100").tax_free
    # The selling fee lowers the gain to 95. One fee to sell and one to buy back.
    assert (sale.gain_eur, sale.fees_eur) == (Decimal("95.00"), Decimal("10"))
    assert sale.saved_after_fees_eur == Decimal("18.50")
    assert _suggest(trades, "15", AAA="100").tax_free == ()


def test_no_room_left_no_price_and_equity_savings_give_nothing() -> None:
    sold = _row(
        trade_date=date(2026, 2, 2),
        action="sell",
        quantity=Decimal("10"),
        unit_price=Decimal("120"),
    )
    full = _suggest([_row(quantity=Decimal("100")), sold], AAA="120")
    assert (full.headroom_eur, full.tax_free) == (Decimal("0.00"), ())
    assert _suggest([_row(quantity=Decimal("100"))]).tax_free == ()
    savings = _suggest([_row(account="osakesaastotili", quantity=Decimal("10"))], AAA="50")
    assert (savings.tax_free, savings.losses, savings.waiting) == ((), (), ())


def test_a_fund_is_sold_in_hundredths_of_a_unit() -> None:
    trades = [_row(instrument="fund", quantity=Decimal("20.55"), unit_price=Decimal("50"))]
    (sale,) = _suggest(trades, AAA="77").tax_free
    assert sale.quantity == Decimal("12.98")
    assert sale.proceeds_eur <= 1000


def _taxed_year() -> list[Transaction]:
    """A taxable gain of 2,000 euros earlier in the year."""

    return [
        _row(ticker="WIN", quantity=Decimal("100"), unit_price=Decimal("30")),
        _row(
            trade_date=date(2026, 2, 2),
            ticker="WIN",
            action="sell",
            quantity=Decimal("100"),
            unit_price=Decimal("50"),
        ),
    ]


def test_a_loss_lowers_the_tax_and_later_lots_with_a_gain_are_left() -> None:
    trades = [
        *_taxed_year(),
        _row(quantity=Decimal("100"), unit_price=Decimal("40")),
        _row(trade_date=date(2025, 1, 2), quantity=Decimal("50"), unit_price=Decimal("20")),
    ]
    found = _suggest(trades, "3", AAA="30")
    (sale,) = found.losses
    assert found.tax_eur == Decimal("600.00")
    assert (sale.quantity, sale.gain_eur) == (Decimal("100"), Decimal("-1003.00"))
    assert sale.tax_saved_eur == Decimal("300.90")
    # No buying back in the same go, so one fee.
    assert sale.saved_after_fees_eur == Decimal("297.90")


def test_only_as_much_loss_as_the_year_needs() -> None:
    trades = [*_taxed_year(), _row(quantity=Decimal("1000"), unit_price=Decimal("40"))]
    (sale,) = _suggest(trades, AAA="30").losses
    assert (sale.quantity, sale.tax_saved_eur) == (Decimal("200"), Decimal("600.00"))
    fewer = simulate_sale(
        trades,
        account=BOOK,
        ticker="AAA",
        quantity=Decimal("199"),
        unit_price_eur=Decimal("30"),
        sold_on=TODAY,
    )
    assert fewer.after.tax_eur > 0


def test_a_loss_sale_that_would_tax_earlier_gains_stays_under_the_limit() -> None:
    trades = [
        _row(ticker="WIN", quantity=Decimal("8"), unit_price=Decimal("10")),
        _row(
            trade_date=date(2026, 2, 2),
            ticker="WIN",
            action="sell",
            quantity=Decimal("8"),
            unit_price=Decimal("100"),
        ),
        _row(
            trade_date=date(2026, 4, 1),
            ticker="WIN",
            action="dividend",
            quantity=Decimal("0"),
            unit_price=None,
            gross_amount=Decimal("3000"),
        ),
        _row(quantity=Decimal("20"), unit_price=Decimal("100")),
        # A small further loss that does not cover the 640 euros it would make taxable.
        _row(trade_date=date(2025, 1, 2), quantity=Decimal("20"), unit_price=Decimal("11")),
    ]
    (sale,) = _suggest(trades, AAA="10").losses
    assert sale.quantity == Decimal("20")
    after = _row(trade_date=TODAY, action="sell", quantity=sale.quantity, unit_price=Decimal("10"))
    assert _tax(trades) - _tax([*trades, after]) == sale.tax_saved_eur


def test_no_loss_is_suggested_when_there_is_no_tax_to_lower() -> None:
    trades = [_row(quantity=Decimal("100"), unit_price=Decimal("40"))]
    assert _suggest(trades, AAA="30").losses == ()


def test_waiting_is_worth_it_only_near_ten_years_and_with_a_large_gain() -> None:
    trades = [
        _row(trade_date=date(2017, 3, 1), quantity=Decimal("10")),
        _row(trade_date=date(2018, 3, 1), quantity=Decimal("10")),
        _row(trade_date=date(2017, 3, 1), ticker="BBB", unit_price=Decimal("900")),
    ]
    (lot,) = _suggest(trades, AAA="200", BBB="1000").waiting
    assert (lot.acquired_on, lot.long_from) == (date(2017, 3, 1), date(2027, 3, 1))
    # 2,000 euros less 20 percent now, and less 40 percent after ten years.
    assert (lot.gain_now_eur, lot.gain_then_eur) == (Decimal("1600.00"), Decimal("1200.00"))
    assert lot.tax_saved_eur == Decimal("120.00")


def test_the_page_points_to_next_year_and_saves_nothing(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    before = paths.transactions_path.read_bytes()
    this_year = load_suggest_page(paths, {}, today=TODAY)
    assert this_year.tax_free == ()
    assert "no room left" in this_year.tax_free_empty
    assert "See 2027" in this_year.tax_free_empty

    page = load_suggest_page(paths, {"year": "2027", "fee": "3"}, today=TODAY)
    (row,) = page.tax_free
    assert (row.name, row.quantity, row.net) == ("POHJOINEN", "80", "29.10 EUR")
    # 1 January is a holiday, and 2 and 3 January 2027 are a weekend.
    assert "2027-01-04" in page.basis
    assert "2026 tax rules" in page.basis
    assert "ATLS.EX" in page.left_out

    client = TestClient(create_app(paths), base_url="http://127.0.0.1")
    simulated = client.get(row.link)
    assert simulated.status_code == 200
    assert "+117.00 EUR" in simulated.text
    assert paths.transactions_path.read_bytes() == before


def test_the_page_opens_from_the_tax_pages_and_explains_a_bad_fee(tmp_path: Path) -> None:
    client = TestClient(create_app(_paths(tmp_path)), base_url="http://127.0.0.1")
    for url in ("/tax", "/tax/simulate"):
        assert 'href="/tax/suggestions"' in client.get(url).text
    page = client.get("/tax/suggestions")
    assert page.status_code == 200
    assert "not investment advice" in page.text
    for fee, message in (("-1", "Fee cannot be negative."), ("abc", "ee")):
        bad = client.get("/tax/suggestions", params={"fee": fee})
        assert bad.status_code == 400
        assert message in bad.text
        assert "Traceback" not in bad.text


def test_the_page_without_purchases_says_what_to_do(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    paths.transactions_path.unlink()
    client = TestClient(create_app(paths), base_url="http://127.0.0.1")
    assert "No purchases to sell from" in client.get("/tax/suggestions").text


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
