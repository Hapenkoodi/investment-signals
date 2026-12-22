"""Company facts from the price source."""

import pytest

from investment_signals.plugins.investing.market import fundamentals_from_info
from investment_signals.plugins.investing.profile import (
    profile_from_info,
    profile_from_row,
    shorten,
    web_address,
)


@pytest.mark.parametrize(("percent", "fraction"), [(0.4, 0.004), (1.0, 0.01), (3.2, 0.032)])
def test_a_dividend_yield_from_yahoo_is_always_a_percent(percent: float, fraction: float) -> None:
    info = {"dividendYield": percent}
    assert fundamentals_from_info("NEWA.EX", info).dividend_yield == pytest.approx(fraction)
    assert profile_from_info(info).dividend_yield == pytest.approx(fraction)


def test_missing_and_odd_values_are_left_empty() -> None:
    odd = {"sector": None, "marketCap": float("nan"), "fullTimeEmployees": True, "country": 7}
    assert profile_from_info(odd) == profile_from_info({})
    assert profile_from_row({"employees": "many"}).employees is None
    assert fundamentals_from_info("NEWA.EX", {}).dividend_yield is None


def test_only_a_web_address_becomes_a_link() -> None:
    assert web_address("https://www.example.com/investors") == "https://www.example.com/investors"
    for value in ("javascript:alert(1)", "www.example.com", "https://", "http://[", None):
        assert web_address(value) == ""


def test_a_long_description_ends_at_a_sentence_or_a_word() -> None:
    assert shorten("One.  Two.") == "One. Two."
    assert shorten("First sentence here. Second one is long.", 30) == "First sentence here."
    assert shorten("word " * 20, 22) == "word word word word…"
