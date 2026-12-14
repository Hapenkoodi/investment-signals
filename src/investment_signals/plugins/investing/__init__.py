"""Investing plugin: market data, risk, retrieval, and a weekly brief."""

from investment_signals.plugins.investing.pipeline import BriefConfig, BriefResult, run_brief

__all__ = ["BriefConfig", "BriefResult", "run_brief"]
