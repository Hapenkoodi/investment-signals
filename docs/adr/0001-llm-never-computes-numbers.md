# 0001. The LLM never computes numbers

## Status

Accepted

## Context

A weekly brief mixes holdings, performance, risk, and tax. Those figures have to match the tables, and they have to be testable without a live model. A draft that invents or copies a number cannot be checked against the code that produced the tables.

## Decision

Ordinary Python computes returns, weights, risk, and tax. The model writes prose only. `accept_or_replace` in `src/investment_signals/core/guardrails.py` retries a draft that contains a digit once, then replaces it. Holdings tables, alerts, the tax section, and the machine-readable facts block are rendered in code.

## Consequences

Commentary stays qualitative. A golden brief can lock the figures with the fake provider. Quoting a figure from the model would require changing this rule and the evals together.
