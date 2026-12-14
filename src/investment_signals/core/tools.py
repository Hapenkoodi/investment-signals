"""A small tool registry.

Agents do not call these tools themselves. The orchestrator calls them and
passes the results to the model as text to interpret. That keeps every figure
in deterministic code. A later plugin, such as forest-property listings,
registers its own tools here.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolError(Exception):
    """A tool name is unknown or the tool rejected its arguments."""


@dataclass(frozen=True)
class Tool:
    """One callable the pipeline can invoke by name."""

    name: str
    description: str
    fn: Callable[..., Any]


class ToolRegistry:
    """Name-indexed tools for one run."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ToolError(f"tool {tool.name} is already registered")
        self._tools[tool.name] = tool

    def invoke(self, name: str, /, **kwargs: Any) -> Any:
        try:
            tool = self._tools[name]
        except KeyError as exc:
            known = ", ".join(sorted(self._tools)) or "none"
            raise ToolError(f"unknown tool {name!r}. Registered tools: {known}") from exc
        return tool.fn(**kwargs)

    def descriptions(self) -> list[tuple[str, str]]:
        return [(tool.name, tool.description) for tool in self._tools.values()]
