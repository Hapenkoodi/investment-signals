"""The heat tables, the world map, and the gauges, against known results."""

import math
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from investment_signals.plugins.investing.alerts import (
    AlertError,
    HoldingLimits,
    PortfolioLimits,
    load_limits,
    load_portfolio_limits,
    save_limits,
)
from investment_signals.plugins.investing.monthly import monthly_returns
from investment_signals.plugins.investing.risk_shares import Pair
from investment_signals.web import world_map
from investment_signals.web.app import create_app
from investment_signals.web.gauges import gauge, load_gauges
from investment_signals.web.heatmaps import MOST_HOLDINGS, correlation_table, month_rows
from investment_signals.web.paths import WebPaths, alerts_path, default_paths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def paths(tmp_path: Path) -> WebPaths:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    found = default_paths(tmp_path)
    ensure_demo_files(found)
    return found


def _token(client: TestClient) -> str:
    return client.get("/").text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]


def test_the_months_multiply_into_the_whole_return() -> None:
    points = [
        (date(2025, 11, 28), 100.0),
        (date(2025, 12, 15), 105.0),
        (date(2025, 12, 31), 110.0),
        (date(2026, 1, 30), 99.0),
        (date(2026, 2, 10), 108.9),
    ]
    found = monthly_returns(points)
    assert [(item.year, item.month) for item in found] == [(2025, 12), (2026, 1), (2026, 2)]
    assert [item.value for item in found] == pytest.approx([0.10, -0.10, 0.10])
    # 30 January 2026 is a Friday, so that month is over. 10 February is not the end of one.
    assert [item.whole for item in found] == [True, True, False]
    assert math.prod(1 + item.value for item in found) == pytest.approx(1.089)


def test_a_first_month_that_starts_in_the_middle_is_not_whole() -> None:
    found = monthly_returns([(date(2026, 1, 12), 100.0), (date(2026, 1, 30), 102.0)])
    assert [(item.month, item.whole) for item in found] == [(1, False)]
    assert monthly_returns([(date(2026, 1, 12), 100.0)]) == []


def test_a_month_without_prices_is_empty_and_not_zero() -> None:
    points = [(date(2025, 12, 31), 100.0), (date(2026, 1, 30), 100.0), (date(2026, 2, 27), 96.0)]
    (row,) = month_rows(monthly_returns(points))
    assert [cell.text for cell in row.months[:3]] == ["0.0", "−4.0", ""]
    assert [(cell.sign, cell.heat) for cell in row.months[:2]] == [("", 0), ("minus", 50)]
    assert row.total == "−4.0%*"


def test_the_correlation_table_pairs_the_right_holdings() -> None:
    names = [("A", "Alpha"), ("B", "Same name"), ("C", "Same name"), ("D", "No history")]
    pairs = [
        Pair("Alpha", "Same name", 0.9, ("A", "B")),
        Pair("Same name", "Same name", -0.5, ("B", "C")),
        Pair("Alpha", "Same name", 0.2, ("C", "A")),
    ]
    table = correlation_table(names, pairs)
    assert table is not None
    assert table.columns == ("Alpha", "Same name")
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["+0.90"],
        ["+0.20", "−0.50"],
    ]
    assert (table.shown, table.all) == (3, 3)
    assert correlation_table(names[:2], pairs[:1]) is None


def test_the_correlation_table_has_only_the_largest_holdings() -> None:
    names = [(f"T{n}", f"Name {n}") for n in range(20)]
    pairs = [
        Pair(one[1], other[1], 0.1, (one[0], other[0]))
        for index, one in enumerate(names)
        for other in names[index + 1 :]
    ]
    table = correlation_table(names, pairs)
    assert table is not None
    assert (table.shown, table.all) == (MOST_HOLDINGS, 20)
    assert table.rows[-1].name == f"Name {MOST_HOLDINGS - 1}"


def test_the_map_colours_the_right_countries() -> None:
    drawn = world_map.draw(
        [
            ("United States", 0.5),
            ("finland", 0.2),
            ("SWE", 0.02),
            ("Singapore", 0.08),
            ("Unknown", 0.2),
        ]
    )
    assert re.findall(r'class="land-(\d)"[^>]*><title>([^<]+)</title>', drawn.svg) == [
        ("3", "Finland: 20.0%"),
        ("1", "Sweden: 2.0%"),
        ("4", "United States of America: 50.0%"),
    ]
    assert drawn.not_drawn == ("Singapore",)


@pytest.mark.parametrize(
    "name",
    ["USA", "United Kingdom", "South Korea", "Czech Republic", "Czechia", "Russia", "Taiwan"]
    + ["Netherlands", "Turkey", "Vietnam", "Norway", "France", "Denmark", "Switzerland"],
)
def test_the_usual_country_names_are_on_the_map(name: str) -> None:
    assert world_map.draw([(name, 1.0)]).not_drawn == ()


def test_the_steps_of_the_map() -> None:
    assert [world_map.step(share) for share in (0.01, 0.03, 0.0999, 0.10, 0.30)] == [1, 2, 2, 3, 4]


@pytest.mark.parametrize(
    ("shares", "limit", "tone"),
    [
        ([("Finland", 0.30), ("Sweden", 0.70 - 0.45)], 40, "within"),
        ([("Finland", 0.40)], 40, "over"),
        # The unknown part could be in the largest country too.
        ([("Finland", 0.30), ("Unknown", 0.15)], 40, "unsure"),
        ([("Finland", 0.30), ("Unknown", 0.05)], 40, "within"),
        ([("Unknown", 1.0)], 40, "unsure"),
    ],
)
def test_a_gauge_says_only_what_is_known(
    shares: list[tuple[str, float]], limit: float, tone: str
) -> None:
    assert gauge("Largest country", shares, limit).tone == tone


def test_a_missing_price_makes_a_gauge_unsure() -> None:
    assert gauge("Largest holding", [("A", 0.9)], 40, missing_price=True).tone == "unsure"


def test_the_two_kinds_of_limits_do_not_delete_each_other(tmp_path: Path) -> None:
    file = tmp_path / "alerts.yaml"
    save_limits(file, {}, PortfolioLimits(country=Decimal("40")))
    save_limits(file, {"A": HoldingLimits(weight=Decimal("20"))})
    assert load_portfolio_limits(file) == PortfolioLimits(country=Decimal("40"))
    save_limits(file, {}, PortfolioLimits(sector=Decimal("35.5")))
    assert load_limits(file) == {"A": HoldingLimits(weight=Decimal("20"))}
    assert load_portfolio_limits(file) == PortfolioLimits(sector=Decimal("35.5"))


def test_a_broken_portfolio_limit_is_told(tmp_path: Path) -> None:
    file = tmp_path / "alerts.yaml"
    file.write_text("holdings: {}\nportfolio: {country: 400}\n", encoding="utf-8")
    with pytest.raises(AlertError):
        load_portfolio_limits(file)


def test_a_limit_from_the_form_becomes_a_gauge(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    assert 'id="limits"' not in client.get("/").text
    assert load_gauges(paths).items == ()
    form = {
        "csrf": _token(client),
        "whole_country": "1",
        "whole_holding": "",
        "whole_sector": "",
    }
    answer = client.post("/alerts", data=form, follow_redirects=False)
    assert answer.status_code == 303
    text = client.get("/").text
    assert 'id="limits"' in text
    assert "Largest country" in text
    assert "Largest sector" not in text
    assert 'name="whole_country" value="1"' in client.get("/alerts").text


def test_a_refused_limit_saves_nothing_and_stays_in_the_field(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    form = {"csrf": _token(client), "whole_country": "400", "whole_holding": "20"}
    answer = client.post("/alerts", data=form)
    assert answer.status_code == 400
    assert "Largest country: a limit is a number above 0" in answer.text
    assert 'name="whole_country" value="400"' in answer.text
    assert not alerts_path(paths).exists()


def test_the_analysis_page_has_the_three_new_parts(paths: WebPaths) -> None:
    text = TestClient(create_app(paths)).get("/analysis").text
    for part in ('id="months"', 'id="map"', 'class="chart world-map"', "correlation-map"):
        assert part in text
    assert "Finland: " in text


def test_the_months_do_not_depend_on_the_period(paths: WebPaths) -> None:
    client = TestClient(create_app(paths))
    found = {
        client.get(f"/analysis?period={code}").text.split('id="months"')[1].split("</table>")[0]
        for code in ("1m", "2y")
    }
    assert len(found) == 1
