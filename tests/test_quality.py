"""Every rule must catch broken data, and leave good data alone. All values are made up."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import Bar, FxBar
from investment_signals.plugins.investing.quality import (
    RULES,
    CheckedData,
    HeldData,
    run_checks,
)
from investment_signals.plugins.investing.quality_checked import (
    CheckedFileError,
    load_checked,
    mark_checked,
    unmark,
)
from investment_signals.plugins.investing.total_return import PriceHistory

TODAY = date(2026, 3, 31)
DAYS = [TODAY - timedelta(days=back) for back in range(20, -1, -1)]


def bars(values: dict[date, float] | None = None) -> list[Bar]:
    return [Bar(day, value) for day, value in (values or good()).items()]


def rates(values: dict[date, float] | None = None) -> list[FxBar]:
    chosen = values or dict.fromkeys(DAYS, 0.9)
    return [FxBar(day, value) for day, value in chosen.items()]


def good() -> dict[date, float]:
    return dict.fromkeys(DAYS, 100.0)


def trade(**changes: object) -> Transaction:
    values: dict[str, object] = {
        "trade_date": DAYS[5],
        "ticker": "DEMO",
        "action": "buy",
        "quantity": Decimal(2),
        "unit_price": Decimal(100),
        "currency": "USD",
        "fx_rate_to_eur": Decimal("0.9"),
        "fee": Decimal(0),
        "account": "book-entry",
    }
    return Transaction.model_validate(values | changes)


def data(**changes: object) -> CheckedData:
    values: dict[str, object] = {
        "today": TODAY,
        "prices": {"DEMO": bars()},
        "rates": {"USD": rates()},
        "totals": {"DEMO": PriceHistory(closes=bars(), dividends=[(DAYS[3], 1.0)], splits=[])},
        "holdings": [HeldData("DEMO", "USD", "USD")],
        "trades": [trade()],
    }
    return CheckedData(**(values | changes))  # type: ignore[arg-type]


def history(closes: list[Bar] | None = None, **changes: object) -> dict[str, PriceHistory]:
    values: dict[str, object] = {"closes": closes or bars(), "dividends": [], "splits": []}
    return {"DEMO": PriceHistory(**(values | changes))}  # type: ignore[arg-type]


def without(first: int, last: int) -> dict[date, float]:
    return {day: 100.0 for index, day in enumerate(DAYS) if not first <= index <= last}


BROKEN: dict[str, CheckedData] = {
    "price-positive": data(prices={"DEMO": bars(good() | {DAYS[4]: 0.0})}),
    "price-duplicate": data(prices={"DEMO": [*bars(), Bar(TODAY, 101.0)]}),
    "price-gap": data(prices={"DEMO": bars(without(4, 12))}),
    "price-jump": data(prices={"DEMO": bars(good() | {TODAY: 50.0})}),
    "price-missing": data(prices={}),
    "price-old": data(prices={"DEMO": bars(without(10, 20))}),
    "manual-old": data(
        prices={}, holdings=[HeldData("DEMO", "USD", "", TODAY - timedelta(days=32))]
    ),
    "currency-differs": data(holdings=[HeldData("DEMO", "USD", "EUR")]),
    "rate-missing": data(rates={}),
    "rate-old": data(rates={"USD": rates({day: 0.9 for day in DAYS[:10]})}),
    "rate-positive": data(rates={"USD": rates(dict.fromkeys(DAYS, 0.9) | {DAYS[4]: 0.0})}),
    "rate-gap": data(rates={"USD": rates({day: 0.9 for day in (*DAYS[:4], *DAYS[13:])})}),
    "rate-jump": data(rates={"USD": rates(dict.fromkeys(DAYS, 0.9) | {TODAY: 1.0})}),
    "dividend-positive": data(totals=history(dividends=[(DAYS[3], -1.0)])),
    "dividend-duplicate": data(totals=history(dividends=[(DAYS[3], 1.0), (DAYS[3], 1.0)])),
    "dividend-large": data(totals=history(dividends=[(DAYS[3], 20.0)])),
    "trade-file": data(trades=[], trade_problem="Row 3 cannot be read."),
    "trade-future": data(trades=[trade(trade_date=TODAY + timedelta(days=1))]),
    "trade-duplicate": data(trades=[trade(), trade()]),
    "trade-euro-rate": data(trades=[trade(currency="EUR", fx_rate_to_eur=Decimal("1.1"))]),
    "trade-rate": data(trades=[trade(fx_rate_to_eur=Decimal("1.111"))]),
    "trade-price": data(trades=[trade(unit_price=Decimal(200))]),
}


def test_good_data_has_no_findings() -> None:
    report = run_checks(data())
    assert report.findings == ()
    assert report.counts["closes"] == len(DAYS)


def test_every_rule_has_broken_data() -> None:
    assert set(BROKEN) == {rule.id for rule in RULES}


@pytest.mark.parametrize("rule", BROKEN)
def test_a_rule_catches_its_broken_data(rule: str) -> None:
    found = run_checks(BROKEN[rule]).findings
    assert rule in {item.rule.id for item in found}
    assert all(item.detail and "nan" not in item.detail for item in found)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_a_close_must_be_a_number(value: float) -> None:
    found = run_checks(data(prices={"DEMO": bars(good() | {DAYS[4]: value})})).findings
    assert "price-positive" in {item.rule.id for item in found}


def test_a_rate_the_wrong_way_round_is_named() -> None:
    found = run_checks(BROKEN["trade-rate"]).findings
    assert "wrong way round" in found[0].detail


def test_a_trade_before_a_split_is_compared_in_todays_units() -> None:
    split = history(splits=[(DAYS[10], 4.0)])
    assert not run_checks(data(totals=split, trades=[trade(unit_price=Decimal(400))])).findings


def test_the_limit_day_is_still_fresh() -> None:
    week_old = bars({day: 100.0 for day in DAYS if day <= TODAY - timedelta(days=7)})
    assert not run_checks(data(prices={"DEMO": week_old})).findings


def test_errors_come_first() -> None:
    both = data(trades=[trade(), trade()], holdings=[HeldData("DEMO", "USD", "EUR")])
    assert [item.rule.severity for item in run_checks(both).findings][0] == "error"


def test_empty_data_can_be_checked() -> None:
    assert run_checks(CheckedData(today=TODAY)).findings == ()


def test_a_checked_finding_is_kept_and_can_be_undone(tmp_path: Path) -> None:
    path = tmp_path / "checked.json"
    key = run_checks(BROKEN["price-jump"]).findings[0].key
    mark_checked(path, key, today=TODAY)
    assert [(item.key, item.day) for item in load_checked(path)] == [(key, "2026-03-31")]
    assert path.stat().st_mode & 0o777 == 0o600
    assert unmark(path, key)
    assert not unmark(path, key)
    assert load_checked(path) == ()


def test_another_value_is_a_new_finding() -> None:
    first = run_checks(BROKEN["price-jump"]).findings[0]
    other = run_checks(data(prices={"DEMO": bars(good() | {TODAY: 40.0})})).findings[0]
    assert first.key != other.key


def test_a_broken_file_of_checked_findings_is_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "checked.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(CheckedFileError):
        mark_checked(path, "key")
    assert path.read_text(encoding="utf-8") == "{"
