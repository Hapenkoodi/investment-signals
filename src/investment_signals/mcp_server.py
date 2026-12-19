"""A local MCP server on stdin and stdout.

The server is read-only. It speaks newline-delimited JSON-RPC. Logs go to
stderr, because stdout is the protocol. It does not listen on a network port.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from investment_signals import __version__
from investment_signals.mcp_tools import TOOLS, ToolError, call_tool
from investment_signals.web.paths import WebPaths, default_paths

_PROTOCOL = "2024-11-05"


def serve(
    paths: WebPaths | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Read MCP messages until stdin closes."""

    incoming = stdin or sys.stdin
    outgoing = stdout or sys.stdout
    resolved = paths or default_paths()
    for line in incoming:
        text = line.strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            _write(outgoing, _error(None, -32700, "Parse error"))
            continue
        if not isinstance(message, dict):
            _write(outgoing, _error(None, -32600, "Invalid request"))
            continue
        reply = handle(message, resolved)
        if reply is not None:
            _write(outgoing, reply)


def handle(message: dict[str, Any], paths: WebPaths) -> dict[str, Any] | None:
    """One JSON-RPC request. A notification returns None."""

    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:
        return None
    if method == "initialize":
        raw_params = message.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}
        requested = params.get("protocolVersion")
        version = requested if isinstance(requested, str) and requested else _PROTOCOL
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "investment-signals", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": list(TOOLS)}}
    if method == "tools/call":
        raw_params = message.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}
        name = str(params.get("name") or "")
        raw_args = params.get("arguments")
        arguments: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        try:
            payload = call_tool(name, arguments, paths)
        except ToolError as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "isError": False,
            },
        }
    return _error(msg_id, -32601, f"Method not found: {method}")


def _error(msg_id: object, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _write(stdout: TextIO, message: dict[str, Any]) -> None:
    stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    stdout.flush()
