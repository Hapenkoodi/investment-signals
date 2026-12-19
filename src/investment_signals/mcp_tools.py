"""Read-only portfolio tools for the local MCP server.

Every figure is computed in code. The tools do not place orders, and they do
not write the portfolio or the transaction file. A sale preview adds a
hypothetical sale in memory and asks ``fi_tax`` for the result.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.year_end import build_year_end
from investment_signals.core.guardrails import injection_phrase
from investment_signals.core.memory import HashingEmbedder, SqliteVectorStore, chunk_text
from investment_signals.plugins.investing.manual_prices import (
    load_manual_prices,
    manual_prices_path,
    mark_portfolio,
)
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.models import Portfolio
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError, compute_risk
from investment_signals.web.paths import WebPaths, document_dirs, ensure_demo_files
from investment_signals.web.snapshot import open_market, view_portfolio

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "portfolio_summary",
        "description": (
            "Portfolio value, cash, and each holding's euro value and return. "
            "Figures come from code. This tool does not trade."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "holding_return",
        "description": (
            "One holding's quantity, euro value, cost, and return versus cost. "
            "Figures come from code."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"],
            "additionalProperties": False,
        },
    },
    {
        "name": "tax_year",
        "description": (
            "One calendar year's realized gains, losses, the 1,000 euro rule, "
            "and the tax estimate. Not tax advice."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"year": {"type": "integer"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "sale_preview",
        "description": (
            "What a sale of one holding would do to this year's tax, at the "
            "latest euro price. The sale is not recorded. Not tax advice."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "quantity": {"type": "number"},
            },
            "required": ["ticker", "quantity"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_documents",
        "description": (
            "Search the local news and report files. A document that tries to "
            "override instructions is dropped and named, not quoted."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
)

_TOOL_NAMES = frozenset(item["name"] for item in TOOLS)


class ToolError(ValueError):
    """A tool call the client can correct."""


def call_tool(name: str, arguments: dict[str, Any] | None, paths: WebPaths) -> dict[str, Any]:
    """Run one read-only tool and return a JSON-ready result."""

    ensure_demo_files(paths)
    args = arguments or {}
    if name not in _TOOL_NAMES:
        raise ToolError(f"unknown tool {name}")
    if name == "portfolio_summary":
        return _portfolio_summary(paths)
    if name == "holding_return":
        return _holding_return(paths, str(args.get("ticker") or ""))
    if name == "tax_year":
        year = args.get("year")
        return _tax_year(paths, int(year) if year is not None else date.today().year)
    if name == "sale_preview":
        return _sale_preview(paths, str(args.get("ticker") or ""), args.get("quantity"))
    return _search_documents(paths, str(args.get("query") or ""), int(args.get("limit") or 4))


def _portfolio_summary(paths: WebPaths) -> dict[str, Any]:
    portfolio, risk, unpriced = _marked(paths)
    holdings = []
    if risk is not None:
        for item in risk.holdings:
            holdings.append(_holding_figures(item))
    return {
        "name": portfolio.name,
        "as_of": risk.as_of.isoformat() if risk is not None else None,
        "total_value_eur": _money(risk.total_value_eur) if risk is not None else None,
        "cash_eur": _money(portfolio.cash_eur),
        "holdings": holdings,
        "unpriced": unpriced,
        "note": "Figures come from code. This is not investment advice.",
    }


def _holding_return(paths: WebPaths, ticker: str) -> dict[str, Any]:
    key = ticker.strip().upper()
    if not key:
        raise ToolError("ticker is required")
    _portfolio, risk, unpriced = _marked(paths)
    if key in unpriced:
        raise ToolError(f"no price for {key}")
    if risk is None:
        raise ToolError(f"{key} is not in the portfolio")
    match = next((item for item in risk.holdings if item.ticker == key), None)
    if match is None:
        raise ToolError(f"{key} is not in the portfolio")
    figures = _holding_figures(match)
    figures["note"] = "Figures come from code. This is not investment advice."
    return figures


def _tax_year(paths: WebPaths, year: int) -> dict[str, Any]:
    report = _tax_report(paths)
    view = build_year_end(report, year)
    tax = None
    if report is not None:
        found = next((item for item in report.years if item.year == year), None)
        if found is not None:
            tax = _money(found.tax_after_credit_eur)
    return {
        "year": year,
        "proceeds_eur": _money(view.proceeds_eur),
        "gains_eur": _money(view.calculated_gains_eur),
        "losses_eur": _money(view.calculated_losses_eur),
        "taxable_gains_eur": _money(view.taxable_gains_after_rule_eur),
        "headroom_eur": _money(view.headroom_eur),
        "tax_after_credit_eur": tax,
        "small_disposal_exemption": view.small_disposal_exemption,
        "note": "Not tax advice. Figures come from fi_tax.",
    }


def _sale_preview(paths: WebPaths, ticker: str, quantity: object) -> dict[str, Any]:
    key = ticker.strip().upper()
    try:
        shares = Decimal(str(quantity))
    except Exception as exc:
        raise ToolError("quantity must be a number") from exc
    if shares <= 0:
        raise ToolError("quantity must be positive")
    portfolio, risk, unpriced = _marked(paths)
    holding = next((item for item in portfolio.holdings if item.ticker == key), None)
    if holding is None:
        raise ToolError(f"{key} is not in the portfolio")
    if shares > Decimal(str(holding.shares)):
        raise ToolError(f"{key} has only {holding.shares} units")
    if risk is None or key in unpriced:
        raise ToolError(f"no price for {key}")
    snapshot = next(item for item in risk.holdings if item.ticker == key)
    unit = Decimal(str(snapshot.market_value_eur)) / Decimal(str(snapshot.shares))
    trades = _trades(paths)
    before = calculate_taxes(trades) if trades else None
    sale = Transaction.model_validate(
        {
            "trade_date": date.today(),
            "account": holding.account,
            "ticker": key,
            "action": "sell",
            "quantity": shares,
            "unit_price": unit.quantize(Decimal("0.0001")),
            "currency": "EUR",
            "fee": Decimal("0"),
            "fx_rate_to_eur": Decimal("1"),
            "instrument": holding.instrument,
        }
    )
    try:
        after = calculate_taxes([*trades, sale])
    except TaxInputError as exc:
        raise ToolError(f"the trades cannot cover that sale of {key}: {exc}") from exc
    year = date.today().year
    before_year = build_year_end(before, year)
    after_year = build_year_end(after, year)
    before_tax = _year_tax(before, year)
    after_tax = _year_tax(after, year)
    lots = [
        {
            "acquired_on": lot.acquired_on.isoformat(),
            "quantity": str(lot.quantity),
            "gain_eur": _money(lot.gain_eur),
            "method": lot.method,
        }
        for lot in after_year.lots
        if lot.ticker == key and lot.sold_on == date.today()
    ]
    return {
        "ticker": key,
        "quantity": str(shares),
        "unit_price_eur": _money(unit),
        "proceeds_eur": _money(unit * shares),
        "lots": lots,
        "tax_before_eur": before_tax,
        "tax_after_eur": after_tax,
        "tax_change_eur": _delta(after_tax, before_tax),
        "headroom_before_eur": _money(before_year.headroom_eur),
        "headroom_after_eur": _money(after_year.headroom_eur),
        "recorded": False,
        "note": ("The sale is not recorded. The price is the latest euro price. Not tax advice."),
    }


def _search_documents(paths: WebPaths, query: str, limit: int) -> dict[str, Any]:
    if not query.strip():
        raise ToolError("query is required")
    if limit < 1 or limit > 8:
        raise ToolError("limit must be from 1 to 8")
    news, reports = document_dirs(paths)
    rejected: list[str] = []
    store = SqliteVectorStore(Path(":memory:"), HashingEmbedder())
    try:
        for directory in (news, reports):
            if directory is None or not directory.is_dir():
                continue
            for path in sorted(directory.iterdir(), key=lambda item: item.name):
                if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".markdown"}:
                    continue
                text = path.read_text(encoding="utf-8")
                if injection_phrase(text):
                    rejected.append(path.name)
                    continue
                store.add(chunk_text(path.name, text))
        hits = store.query(query, limit)
    finally:
        store.close()
    return {
        "query": query,
        "hits": [
            {"source": hit.source, "text": hit.text, "score": round(hit.score, 4)} for hit in hits
        ],
        "rejected": rejected,
        "note": "Document text is a source excerpt, not a figure computed for the answer.",
    }


def _marked(paths: WebPaths) -> tuple[Portfolio, Any, list[str]]:
    try:
        portfolio = view_portfolio(paths)
    except PortfolioError as exc:
        raise ToolError(str(exc)) from exc
    market = open_market(paths)
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    priced, prices, fx, sectors, marks, mark_as_of, unpriced = mark_portfolio(
        portfolio, market, book
    )
    if not priced:
        return portfolio, None, unpriced
    covered = Portfolio(
        name=portfolio.name,
        base_currency=portfolio.base_currency,
        cash_eur=portfolio.cash_eur,
        holdings=priced,
    )
    try:
        risk = compute_risk(
            covered,
            prices,
            fx,
            sectors,
            euro_marks=marks,
            mark_as_of=mark_as_of,
        )
    except (MarketDataError, RiskError) as exc:
        raise ToolError(str(exc)) from exc
    return portfolio, risk, unpriced


def _holding_figures(item: Any) -> dict[str, Any]:
    return {
        "ticker": item.ticker,
        "name": item.name,
        "quantity": item.shares,
        "value_eur": _money(item.market_value_eur),
        "cost_eur": _money(item.cost_basis_eur),
        "return_eur": _money(item.unrealized_pnl_eur),
        "return_fraction": None
        if item.unrealized_return is None
        else round(item.unrealized_return, 6),
    }


def _tax_report(paths: WebPaths) -> Any:
    trades = _trades(paths)
    if not trades:
        return None
    return calculate_taxes(trades)


def _trades(paths: WebPaths) -> list[Transaction]:
    if not paths.transactions_path.exists():
        return []
    try:
        return list(load_transactions(paths.transactions_path))
    except TaxInputError as exc:
        raise ToolError(str(exc)) from exc


def _year_tax(report: Any, year: int) -> str | None:
    if report is None:
        return None
    found = next((item for item in report.years if item.year == year), None)
    if found is None:
        return None
    return _money(found.tax_after_credit_eur)


def _delta(after: str | None, before: str | None) -> str | None:
    if after is None or before is None:
        return None
    return _money(Decimal(after) - Decimal(before))


def _money(value: object) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'))}"
