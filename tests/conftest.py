"""Shared test setup."""

from collections.abc import Iterator

import pytest

from investment_signals.plugins.investing.market import clear_live_markets


@pytest.fixture(autouse=True)
def _fresh_live_markets() -> Iterator[None]:
    # build_market shares yfinance adapters for a while. Tests must not.
    clear_live_markets()
    yield
    clear_live_markets()
