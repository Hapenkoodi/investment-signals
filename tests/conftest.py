"""Shared test setup."""

import socket
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from investment_signals.plugins.investing import feed_fetch, suggestions
from investment_signals.plugins.investing.feed_fetch import reset_feed_refresh
from investment_signals.plugins.investing.market import clear_live_markets
from investment_signals.plugins.investing.price_store import reset_price_refresh
from investment_signals.web.suggestions import reset_suggestions


@pytest.fixture(autouse=True)
def _fresh_live_markets(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # build_market shares yfinance adapters for a while. Tests must not.
    clear_live_markets()
    reset_price_refresh()
    reset_suggestions()
    reset_feed_refresh()

    def offline(*_args: object) -> list[dict[str, object]]:
        raise OSError("tests do not call the screener")

    def no_names(*_args: object, **_kwargs: object) -> list[object]:
        raise OSError("tests do not look up a host")

    # Every feed starts with a name lookup, so this keeps all of them off the network.
    monkeypatch.setattr(
        feed_fetch,
        "socket",
        SimpleNamespace(getaddrinfo=no_names, SOCK_STREAM=socket.SOCK_STREAM),
    )
    monkeypatch.setattr(suggestions, "yfinance_quotes", offline)
    monkeypatch.setattr("investment_signals.web.suggestions.yfinance_info", offline)
    # The key decides the default provider, and a developer's own must not start a paid run.
    monkeypatch.delenv("POE_API_KEY", raising=False)
    yield
    reset_feed_refresh()
    reset_suggestions()
    reset_price_refresh()
    clear_live_markets()
