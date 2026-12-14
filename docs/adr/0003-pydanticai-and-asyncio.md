# 0003. PydanticAI plus a thin asyncio orchestrator

## Status

Accepted

## Context

The pipeline is a short sequence of named stages, with one concurrent group for the commentary agents. A graph framework such as LangGraph would own that control flow. The stages themselves are ordinary async functions.

## Decision

PydanticAI runs each agent. `Orchestrator` in `src/investment_signals/core/orchestrator.py` runs the stages in order and records a span for each one. The pipeline depends on the `TextCompleter` port, not on the framework. Tests use a scripted `FunctionModel`. Parallel commentary is an `asyncio.gather` inside a stage, recorded as child spans.

## Consequences

There is no graph to inspect. Replacing PydanticAI means implementing `TextCompleter`. `tests/test_core.py` checks that parallel work stays nested under the parent span. OpenAI, Anthropic, and Ollama constructors in `core/llm.py` are unused by this version.
