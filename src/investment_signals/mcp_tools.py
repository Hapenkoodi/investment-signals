"""Read-only portfolio tools for the local MCP server.

Every figure is computed in code. The tools do not place orders, and they do
not write the portfolio or the transaction file. A sale preview adds a
hypothetical sale in memory and asks ``fi_tax`` for the result.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fi_tax import calculate_taxes, load_transactions, simulate_sale
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.year_end import build_year_end
from investment_signals.core.guardrails import injection_phrase
from investment_signals.core.memory import HashingEmbedder, SqliteVectorStore, chunk_text
from investment_signals.plugins.investing.market import MarketDataError
from investment_signals.plugins.investing.models import Portfolio, RiskReport
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.web.paths import WebPaths, document_dirs, ensure_demo_files
from investment_signals.web.snapshot import marked_holdings, unit_prices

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
            "latest euro price: actual and deemed cost lot by lot, the 1,000 euro "
            "limit, and how losses are used. The sale is not recorded. Not tax advice."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "quantity": {"type": "number"},
                "fee_eur": {"type": "number"},
                "account": {"type": "string"},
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
        return _sale_preview(paths, args)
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


def _sale_preview(paths: WebPaths, args: dict[str, Any]) -> dict[str, Any]:
    key = str(args.get("ticker") or "").strip().upper()
    shares = _amount(args.get("quantity"), "quantity")
    fee = _amount(args.get("fee_eur") or 0, "fee_eur")
    portfolio, risk, unpriced = _marked(paths)
    holding = next((item for item in portfolio.holdings if item.ticker == key), None)
    if holding is None:
        raise ToolError(f"{key} is not in the portfolio")
    unit = unit_prices(risk).get(key)
    if unit is None or key in unpriced:
        raise ToolError(f"no price for {key}")
    trades = _trades(paths)
    try:
        account = _sale_account(trades, key, str(args.get("account") or ""), holding.account)
        result = simulate_sale(
            trades,
            account=account,
            ticker=key,
            quantity=shares,
            unit_price_eur=unit,
            fee_eur=fee,
            sold_on=date.today(),
        )
    except TaxInputError as exc:
        raise ToolError(f"cannot preview that sale of {key}: {exc}") from exc
    before, after = result.before, result.after
    return {
        "ticker": key,
        "account": account,
        "quantity": str(shares),
        "unit_price_eur": _money(unit),
        "proceeds_eur": _money(result.proceeds_eur),
        "fee_eur": _money(result.fee_eur),
        "gain_eur": _money(result.gain_eur),
        "lots": [
            {
                "acquired_on": lot.acquired_on.isoformat(),
                "quantity": str(lot.quantity),
                "actual_cost_eur": _money(lot.actual_deduction_eur),
                "deemed_cost_eur": _money(lot.deemed_deduction_eur),
                "method": lot.method,
                "gain_eur": _money(lot.gain_eur),
            }
            for lot in result.lots
        ],
        "tax_before_eur": _money(before.tax_eur),
        "tax_after_eur": _money(after.tax_eur),
        "tax_change_eur": _money(result.tax_change_eur),
        "headroom_before_eur": _money(before.headroom_eur),
        "headroom_after_eur": _money(after.headroom_eur),
        "losses_used_on_gains_eur": _money(after.losses_on_gains_eur),
        "losses_used_on_other_income_eur": _money(after.losses_on_other_income_eur),
        "losses_left_eur": _money(after.losses_left_eur),
        "equity_savings_account": result.inside_equity_savings_account,
        "recorded": False,
        "note": ("The sale is not recorded. The price is the latest euro price. Not tax advice."),
    }


def _sale_account(trades: list[Transaction], ticker: str, asked: str, held_in: str) -> str:
    """The account whose lots are sold: the one asked for, or the only sensible one."""

    accounts = [name for name, held in calculate_taxes(trades).open_lots if held == ticker]
    for wanted in (asked, held_in):
        if wanted.strip().casefold() in accounts:
            return wanted.strip().casefold()
        if wanted is asked and asked.strip():
            raise TaxInputError(f"no open lots in account {asked}")
    if len(accounts) > 1:
        raise TaxInputError(f"name the account, one of: {', '.join(sorted(accounts))}")
    if not accounts:
        raise TaxInputError("the transactions have no open lots for it")
    return accounts[0]


def _amount(value: object, name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ToolError(f"{name} must be a number") from exc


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


def _marked(paths: WebPaths) -> tuple[Portfolio, RiskReport | None, list[str]]:
    try:
        return marked_holdings(paths)
    except (PortfolioError, MarketDataError, RiskError) as exc:
        raise ToolError(str(exc)) from exc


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


def _money(value: object) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'))}"
