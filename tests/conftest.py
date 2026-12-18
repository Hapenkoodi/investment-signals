"""Shared test setup."""

from collections.abc import Iterator

import pytest

from investment_signals.plugins.investing.market import clear_live_markets
from investment_signals.plugins.investing.price_store import reset_price_refresh


@pytest.fixture(autouse=True)
def _fresh_live_markets() -> Iterator[None]:
    # build_market shares yfinance adapters for a while. Tests must not.
    clear_live_markets()
    reset_price_refresh()
    yield
    reset_price_refresh()
    clear_live_markets()
