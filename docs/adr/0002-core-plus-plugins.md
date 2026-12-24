# 0002. Domain-agnostic core plus plugins

## Status

Accepted

## Context

The first product is a stock brief. A forest-property monitor is planned for v0.5. That second domain should not require a second runner, a second trace store, or a second guardrail implementation.

## Decision

`src/investment_signals/core/` owns the orchestrator, the tool registry, memory, guardrails, observability, and storage. A plugin contributes tools and stages through `src/investment_signals/plugins/base.py`. `InvestingPlugin` is available. `ForestPlugin` is registered in `plugins/registry.py` and is not implemented.

## Consequences

A new domain does not fork the runner. Plugin code uses the ports in `core/interfaces.py` rather than a vendor SDK. The forest plugin was written in version 1.7.0, and the core did not change ([ADR 0012](0012-forest-listings-without-scraping.md)).
