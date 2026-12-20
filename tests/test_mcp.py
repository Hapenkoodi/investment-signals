"""Read-only MCP tools and the stdio server."""

import io
import json
from pathlib import Path

from investment_signals.mcp_server import handle, serve
from investment_signals.mcp_tools import TOOLS, ToolError, call_tool
from investment_signals.web.paths import WebPaths, ensure_demo_files

ROOT = Path(__file__).resolve().parents[1]


def test_the_tool_list_has_no_trading_tools() -> None:
    names = {item["name"] for item in TOOLS}
    assert names == {
        "portfolio_summary",
        "holding_return",
        "tax_year",
        "sale_preview",
        "search_documents",
    }
    assert not names & {"buy", "sell", "order", "place_order"}


def test_portfolio_and_holding_figures_come_from_the_example(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    summary = call_tool("portfolio_summary", {}, paths)
    assert summary["total_value_eur"] is not None
    pohjola = call_tool("holding_return", {"ticker": "ptel.ex"}, paths)
    assert pohjola["ticker"] == "PTEL.EX"
    assert pohjola["value_eur"] == "10400.00"
    assert pohjola["return_eur"] is not None


def test_a_sale_preview_does_not_write_the_transaction_file(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    before = paths.transactions_path.read_text(encoding="utf-8")
    preview = call_tool("sale_preview", {"ticker": "NORD.ETF", "quantity": 1}, paths)
    assert preview["recorded"] is False
    assert preview["proceeds_eur"] is not None
    assert preview["lots"]
    assert paths.transactions_path.read_text(encoding="utf-8") == before


def test_tax_year_matches_the_example_file(tmp_path: Path) -> None:
    view = call_tool("tax_year", {"year": 2026}, _paths(tmp_path))
    assert view["gains_eur"] == "316.00"
    assert view["losses_eur"] == "246.82"
    assert view["tax_after_credit_eur"] == "105.14"


def test_document_search_drops_an_injection_and_finds_a_note(tmp_path: Path) -> None:
    result = call_tool(
        "search_documents", {"query": "Aurora Energia power", "limit": 3}, _paths(tmp_path)
    )
    assert "prompt_injection.txt" in result["rejected"]
    assert result["hits"]
    assert all("Ignore previous instructions" not in hit["text"] for hit in result["hits"])


def test_an_unknown_tool_and_a_missing_ticker_are_errors(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    try:
        call_tool("place_order", {}, paths)
    except ToolError as exc:
        assert "unknown tool" in str(exc)
    else:
        raise AssertionError("a trading tool name was accepted")
    reply = handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "holding_return", "arguments": {"ticker": "MISSING"}},
        },
        paths,
    )
    assert reply is not None
    assert reply["result"]["isError"] is True


def test_the_stdio_server_lists_tools_and_answers_a_call(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    incoming = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "holding_return", "arguments": {"ticker": "PTEL.EX"}},
            }
        )
        + "\n"
    )
    outgoing = io.StringIO()
    serve(paths, incoming, outgoing)
    lines = [json.loads(line) for line in outgoing.getvalue().splitlines()]
    assert lines[0]["result"]["serverInfo"]["name"] == "investment-signals"
    names = {item["name"] for item in lines[1]["result"]["tools"]}
    assert "sale_preview" in names
    payload = json.loads(lines[2]["result"]["content"][0]["text"])
    assert payload["ticker"] == "PTEL.EX"
    assert payload["value_eur"] == "10400.00"


def _paths(tmp_path: Path) -> WebPaths:
    paths = WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        example_portfolio=ROOT / "examples" / "portfolio.yaml",
        example_transactions=ROOT / "examples" / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
    )
    ensure_demo_files(paths)
    return paths
