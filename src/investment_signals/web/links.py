"""Links from a security to its Indicators page.

``stock_link`` is a template function. It links only a security that has a
page, so a ticker the app cannot describe stays plain text and never leads
to a missing page.
"""

from __future__ import annotations

from collections.abc import Container
from html import escape
from urllib.parse import quote

from jinja2 import pass_context
from jinja2.runtime import Context
from markupsafe import Markup

from investment_signals.web.paths import WebPaths


class StockPages:
    """The tickers that have an Indicators page, read once and only when needed."""

    def __init__(self, paths: WebPaths) -> None:
        self._paths = paths
        self._known: frozenset[str] | None = None

    def __contains__(self, ticker: object) -> bool:
        if self._known is None:
            from investment_signals.web.stock import known_tickers

            self._known = known_tickers(self._paths)
        return ticker in self._known


def stock_href(ticker: str, *, static: bool = False) -> str:
    """The address of the Indicators page. The public demo has one file per page."""

    name = quote(ticker, safe="")
    return f"stock-{name}.html" if static else f"/stocks/{name}"


def linked(ticker: str, text: str, pages: Container[str], *, static: bool = False) -> Markup:
    """``text`` as a link to the page of ``ticker``, or as plain text without a page."""

    key = ticker.strip().upper()
    if not key or key not in pages:
        return Markup(escape(text))
    return Markup(f'<a href="{escape(stock_href(key, static=static))}">{escape(text)}</a>')


@pass_context
def stock_link(context: Context, ticker: str, text: str = "") -> Markup:
    """For templates: ``{{ stock_link(row.ticker, row.name) }}``."""

    pages = context.get("stock_pages") or ()
    return linked(ticker, text or ticker, pages, static=bool(context.get("static_mode")))
