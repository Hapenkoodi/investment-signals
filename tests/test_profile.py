"""Company facts from the price source."""

import pytest

from investment_signals.plugins.investing.market import fundamentals_from_info
from investment_signals.plugins.investing.profile import (
    Profile,
    lead,
    merge_profiles,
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


def test_the_lead_is_the_first_sentence_and_not_cut_at_an_abbreviation() -> None:
    first = "Example Works Inc. Nordic makes pumps for the U.S. Navy and St. Example."
    assert lead(f"{first} It was founded in 1999. It has two plants.") == first
    assert lead("Makes pumps") == "Makes pumps"
    assert lead("") == ""
    assert lead("pumps and valves " * 30).endswith("…")


def test_a_later_answer_fills_gaps_and_keeps_saved_facts() -> None:
    saved = Profile(currency="EUR", market_cap=5.0, summary="Makes pumps.")
    info = {"marketCap": 9.0, "industry": "Pumps", "longBusinessSummary": "Makes pumps. And taps."}
    merged = merge_profiles(saved, profile_from_info(info))
    assert merged == Profile(
        industry="Pumps",
        currency="EUR",
        market_cap=5.0,
        summary="Makes pumps. And taps.",
        complete=True,
    )
    assert merge_profiles(merged, profile_from_info({})) == merged
    assert merge_profiles(None, None) is None
