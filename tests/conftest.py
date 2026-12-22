"""Shared test setup."""

from collections.abc import Iterator

import pytest

from investment_signals.plugins.investing import suggestions
from investment_signals.plugins.investing.market import clear_live_markets
from investment_signals.plugins.investing.price_store import reset_price_refresh
from investment_signals.web.suggestions import reset_suggestions


@pytest.fixture(autouse=True)
def _fresh_live_markets(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # build_market shares yfinance adapters for a while. Tests must not.
    clear_live_markets()
    reset_price_refresh()
    reset_suggestions()

    def offline(*_args: object) -> list[dict[str, object]]:
        raise OSError("tests do not call the screener")

    monkeypatch.setattr(suggestions, "yfinance_quotes", offline)
    monkeypatch.setattr("investment_signals.web.suggestions.yfinance_info", offline)
    # The key decides the default provider, and a developer's own must not start a paid run.
    monkeypatch.delenv("POE_API_KEY", raising=False)
    yield
    reset_suggestions()
    reset_price_refresh()
    clear_live_markets()
