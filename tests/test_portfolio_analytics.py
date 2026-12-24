"""Attribution, money-weighted return, risk shares, and scenarios, against known results."""

import math
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fi_tax.models import Transaction
from investment_signals.plugins.investing.attribution import attribute, money_weighted
from investment_signals.plugins.investing.market import fundamentals_from_info
from investment_signals.plugins.investing.models import Bar, FxBar
from investment_signals.plugins.investing.risk_shares import (
    WEEKS,
    Position,
    risk_picture,
    scenarios,
    weekly_changes,
)
from investment_signals.plugins.investing.total_return import (
    PriceHistory,
    UnitPath,
    total_return,
)
from investment_signals.web import periods
from investment_signals.web.analysis_page import load_analysis
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths, default_paths, ensure_demo_files
from investment_signals.web.performance import load_performance

ROOT = Path(__file__).resolve().parents[1]
START = date(2026, 1, 5)


def _day(offset: int) -> date:
    return START + timedelta(days=offset)


def _bars(*closes: float) -> tuple[Bar, ...]:
    return tuple(Bar(_day(offset), close) for offset, close in enumerate(closes))


def _rates(*values: float) -> list[FxBar]:
    return [FxBar(_day(offset), value) for offset, value in enumerate(values)]


def _trade(action: str, day: date, quantity: str, price: str, fee: str = "0") -> Transaction:
    return Transaction(
        trade_date=day,
        account="arvo-osuustili",
        ticker="A.EX",
        action=action,  # type: ignore[arg-type]
        quantity=Decimal(quantity),
        unit_price=Decimal(price),
        currency="EUR",
        fee=Decimal(fee),
        fx_rate_to_eur=Decimal(1),
    )


def test_the_three_parts_of_one_day() -> None:
    # 10 units: 100 USD at 0.90 becomes 110 USD at 0.80, and pays 5 USD.
    paths = [UnitPath("A.EX", "A", "USD", 10.0)]
    histories = {"A.EX": PriceHistory(_bars(100, 110), dividends=((_day(1), 5.0),))}
    found = attribute(paths, histories, {"USD": _rates(0.90, 0.80)}, START)
    assert found is not None
    part = found.parts[0]
    assert part.price == pytest.approx(10 * 0.80 / 90)
    assert part.fx == pytest.approx(100 * -0.10 / 90)
    assert part.dividends == pytest.approx(5 * 0.80 / 90)
    assert part.total == pytest.approx((110 * 0.80 + 5 * 0.80) / 90 - 1)
    assert found.euros == pytest.approx(10 * (110 * 0.80 + 5 * 0.80 - 90))


def test_the_parts_add_up_over_trades_splits_and_currencies() -> None:
    paths = [
        UnitPath("A.EX", "A", "EUR", 30.0, ((_day(2), 5.0), (_day(4), 10.0))),
        UnitPath("B.EX", "B", "USD", 0.0, ((_day(3), -7.0),)),
        UnitPath("C.EX", "C", "SEK", 4.0),
    ]
    histories = {
        "A.EX": PriceHistory(_bars(10, 11, 9, 12, 13, 12), ((_day(2), 0.5),), ((_day(3), 2.0),)),
        "B.EX": PriceHistory(_bars(50, 55, 40, 45, 60, 70)),
        # The history begins later than the period.
        "C.EX": PriceHistory(_bars(1, 1, 100, 90, 95, 99)[2:]),
    }
    fx = {"USD": _rates(0.9, 0.8, 0.85, 0.9, 1.0, 1.1), "SEK": _rates(*[0.1, 0.09] * 3)}
    whole = total_return(paths, histories, fx, START)
    found = attribute(paths, histories, fx, START)
    assert found is not None
    assert whole.total is not None
    assert found.total == pytest.approx(whole.total, abs=1e-12)
    without = sum(part.price + part.fx for part in found.parts)
    assert found.total - without == pytest.approx(sum(part.dividends for part in found.parts))


def test_the_euros_count_purchases_sales_and_fees() -> None:
    # 10 units at 10, 10 more at 12 with a fee of 3, and 5 sold at 15 with a fee of 2.
    path = UnitPath("A.EX", "A", "EUR", 15.0, ((_day(1), 10.0), (_day(2), -5.0)))
    trades = [_trade("buy", _day(1), "10", "12", "3"), _trade("sell", _day(2), "5", "15", "2")]
    found = attribute([path], {"A.EX": PriceHistory(_bars(10, 12, 15, 14))}, {}, START, trades)
    assert found is not None
    gain = found.gains[0]
    assert (gain.opening, gain.bought, gain.sold, gain.closing) == (100, 123, 73, 210)
    assert found.euros == 60


def test_a_missing_purchase_leaves_the_holding_out_of_the_euros() -> None:
    path = UnitPath("A.EX", "A", "EUR", 0.0, ((_day(1), 10.0),))
    other = UnitPath("B.EX", "B", "EUR", 1.0)
    histories = {
        "A.EX": PriceHistory(_bars(10, 12, 15)),
        "B.EX": PriceHistory(_bars(10, 12, 15)),
    }
    found = attribute([path, other], histories, {}, START)
    assert found is not None
    assert found.not_counted == ("A",)
    assert [gain.ticker for gain in found.gains] == ["B.EX"]


def test_the_money_weighted_return_of_a_published_example() -> None:
    # The example in Microsoft's documentation of XIRR: 37.34 percent a year.
    flows = [
        (date(2008, 1, 1), -10_000.0),
        (date(2008, 3, 1), 2_750.0),
        (date(2008, 10, 30), 4_250.0),
        (date(2009, 2, 15), 3_250.0),
        (date(2009, 4, 1), 2_750.0),
    ]
    first, last = flows[0][0], flows[-1][0]
    found = money_weighted(flows, first, last)
    assert found is not None
    assert (1 + found) ** (365 / (last - first).days) - 1 == pytest.approx(0.373362535, abs=1e-6)


def test_the_two_returns_agree_without_new_money_and_differ_with_it() -> None:
    history = {"A.EX": PriceHistory(_bars(10, 20, 10))}
    still = attribute([UnitPath("A.EX", "A", "EUR", 1.0)], history, {}, START)
    assert still is not None
    assert still.money_weighted == pytest.approx(0.0, abs=1e-9)
    # Bought ten times more at the top, so the money did badly while the holding stayed level.
    path = UnitPath("A.EX", "A", "EUR", 11.0, ((_day(1), 10.0),))
    late = attribute([path], history, {}, START, [_trade("buy", _day(1), "10", "20")])
    assert late is not None
    assert late.total == pytest.approx(0.0, abs=1e-12)
    assert late.money_weighted is not None
    assert late.money_weighted < -0.4


@pytest.mark.parametrize("flows", [[], [(START, 5.0), (_day(9), 5.0)]])
def test_without_money_in_there_is_no_money_weighted_return(
    flows: list[tuple[date, float]],
) -> None:
    assert money_weighted(flows, START, _day(9)) is None


def _weekly(changes: np.ndarray) -> list[Bar]:
    closes = 100.0 * np.cumprod(np.concatenate([[1.0], 1.0 + changes]))
    return [Bar(_day(7 * week), float(close)) for week, close in enumerate(closes)]


def test_the_risk_shares_match_the_covariance_matrix_of_numpy() -> None:
    draw = np.random.default_rng(7)
    common = draw.normal(0, 0.02, WEEKS)
    changes = np.array([common + draw.normal(0, 0.01, WEEKS), 2 * common, -0.5 * common])
    names = ["A", "B", "C"]
    values = np.array([470.0, 290.0, 110.0])
    picture = risk_picture(
        [Position(n, n, "EUR", float(v)) for n, v in zip(names, values, strict=True)],
        {n: _weekly(row) for n, row in zip(names, changes, strict=True)},
        {},
        960.0,
    )
    assert picture is not None
    weights = values / 960.0
    matrix = np.cov(changes)
    variance = weights @ matrix @ weights
    expected = dict(zip(names, weights * (matrix @ weights) / variance, strict=True))
    shares = {item.ticker: item.share for item in picture.shares}
    assert shares == pytest.approx(expected)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["C"] < 0
    assert picture.volatility == pytest.approx(math.sqrt(variance * 52))
    found = {(pair.left, pair.right): pair.correlation for pair in picture.pairs}
    assert found["B", "C"] == pytest.approx(-1.0)
    assert found["A", "B"] == pytest.approx(np.corrcoef(changes)[0, 1])


def test_a_short_or_stopped_history_is_left_out() -> None:
    full = _weekly(np.zeros(WEEKS))
    last = full[-1].date
    assert weekly_changes(full, None, last) == pytest.approx([0.0] * WEEKS)
    assert weekly_changes(full[1:], None, last) is None
    assert weekly_changes(full[:-2], None, last) is None
    assert weekly_changes(full, [], last) is None


def test_the_scenarios_are_known_sums() -> None:
    held = [Position("A", "A", "EUR", 600.0), Position("B", "B", "USD", 400.0)]
    found = {row.title: row.euros for row in scenarios(held, [("ETF", 0.7), ("Energy", 0.3)], None)}
    assert found == pytest.approx(
        {
            "Everything falls": -300.0,
            "The euro gets stronger": -40.0,
            "Both at once": -(600 * 0.3 + 400 * (1 - 0.7 * 0.9)),
            "The largest sector falls: Energy": -90.0,
            "The largest holding halves: A": -300.0,
        }
    )


def test_the_worst_four_weeks_are_found() -> None:
    changes = np.zeros(WEEKS)
    changes[10:14] = -0.05
    picture = risk_picture([Position("A", "A", "EUR", 800.0)], {"A": _weekly(changes)}, {}, 960.0)
    assert picture is not None
    assert picture.worst is not None
    begin, end, euros = picture.worst
    assert (begin, end) == (_day(70), _day(98))
    assert euros == pytest.approx(800 * (0.95**4 - 1))


def test_yahoo_without_a_currency_is_not_taken_as_dollars() -> None:
    assert fundamentals_from_info("DEMO.F", {"shortName": "Demo"}).currency == ""
    assert fundamentals_from_info("DEMO.F", {"currency": "eur"}).currency == "EUR"


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    made = default_paths(tmp_path)
    ensure_demo_files(made)
    return made


def _number(text: str) -> float:
    return float(re.sub(r"[^0-9.−-]", "", text).replace("−", "-"))


@pytest.mark.parametrize("period", [item.code for item in periods.PERIODS])
def test_the_page_splits_the_return_of_the_portfolio_page(paths: WebPaths, period: str) -> None:
    page = load_analysis(paths, period)
    assert page.return_problem == ""
    assert page.time_weighted.text == load_performance(paths, period).total
    assert page.parts_total is not None
    assert sum(_number(row.total.text) for row in page.parts) == pytest.approx(
        _number(page.parts_total.total.text), abs=0.01 * len(page.parts)
    )
    assert page.currencies[-1].total == page.parts_total.total
    assert page.currencies[-1].fx == page.parts_total.fx


def test_the_shares_on_the_page_add_up(paths: WebPaths) -> None:
    page = load_analysis(paths)
    assert sum(_number(row.share) for row in page.shares) == pytest.approx(100, abs=1)
    # The example fund has only a manual price, so its movement is not known.
    assert page.risk_left_out == ("Pohjoinen Kasvurahasto",)
    assert len(page.scenarios) == 6


def test_the_portfolio_page_leads_to_the_analysis(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    assert 'href="/analysis?period=1y"' in client.get("/?period=1y").text
    text = client.get("/analysis?period=1y").text
    assert "Return, 1 year" in text
    assert "not a forecast" in text


def test_a_broken_portfolio_file_is_told(paths: WebPaths) -> None:
    paths.portfolio_path.write_text("holdings: 5\n", encoding="utf-8")
    answer = TestClient(create_app(paths)).get("/analysis")
    assert answer.status_code == 200
    assert 'role="alert"' in answer.text
