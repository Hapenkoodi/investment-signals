"""Render the weekly brief. Tables and alerts come from the risk report.

The model contributes only the summary, the section notes, and the action
list. Those strings have already passed the digit guardrail.
"""

import json
import re

from investment_signals import __version__
from investment_signals.plugins.investing.format import eur, money_number, pct, ratio_number
from investment_signals.plugins.investing.models import (
    CoordinatorDraft,
    Fundamentals,
    PolicyRate,
    RiskReport,
    SectionCommentary,
)

DISCLAIMER = (
    "Not financial advice. This brief is a research aid for a personal "
    "portfolio. It is not a recommendation to buy, sell, or hold any security."
)

_FACTS = re.compile(r"<!-- investment-signals:facts\n(.*)\n-->", re.DOTALL)


def render_brief(
    *,
    portfolio_name: str,
    provider: str,
    market_source: str,
    risk: RiskReport,
    fundamentals: list[Fundamentals],
    policy: PolicyRate,
    data_notes: SectionCommentary,
    risk_notes: SectionCommentary,
    news_notes: SectionCommentary,
    coordinator: CoordinatorDraft,
    excerpts: list[tuple[str, str]],
    rejected_documents: list[str],
    guardrail_notes: list[str],
) -> str:
    """Build the markdown brief, including a machine-readable facts block."""

    lines = [
        f"# Weekly portfolio brief: {portfolio_name}",
        "",
        f"**As of:** {risk.as_of.isoformat()}",
        f"**Provider:** {provider}",
        f"**Market data:** {market_source}",
        "",
        f"> {DISCLAIMER}",
        "",
        "## Summary",
        "",
        f"### {coordinator.headline}",
        "",
    ]
    lines.extend(_paragraphs(coordinator.summary))
    lines.extend(["Reading order:", ""])
    lines.extend(f"- {item}" for item in coordinator.actions)
    lines.extend(["", "## Holdings", ""])
    lines.extend(_holdings_table(risk))
    lines.extend(["", "## Performance", ""])
    lines.extend(_performance(risk, policy))
    lines.extend(["", "### Data notes", "", f"**{data_notes.headline}**", ""])
    lines.extend(_paragraphs(data_notes.paragraphs))
    lines.extend(["", "### Fundamentals", ""])
    lines.extend(_fundamentals_table(fundamentals, market_source))
    lines.extend(["", "## Risk", ""])
    lines.extend(_risk_lines(risk))
    lines.extend(["", "### Sector weights", ""])
    lines.extend(_sector_table(risk))
    lines.extend(["", "### Risk notes", "", f"**{risk_notes.headline}**", ""])
    lines.extend(_paragraphs(risk_notes.paragraphs))
    lines.extend(["", "## News", ""])
    lines.extend(_news(excerpts, rejected_documents, news_notes))
    lines.extend(["", "## Alerts", ""])
    if risk.alerts:
        for alert in risk.alerts:
            lines.append(f"- **{alert.severity}** `{alert.code}`: {alert.message}")
    else:
        lines.append("No rule fired on this portfolio.")
    lines.extend(["", "## Method", ""])
    lines.extend(_method(risk, market_source, guardrail_notes))
    lines.extend(["", embed_facts(facts_payload(risk)), ""])
    return "\n".join(lines)


def facts_payload(risk: RiskReport) -> dict[str, object]:
    """Figures a test can compare with an independent calculation."""

    volatility = None if risk.volatility_annual is None else ratio_number(risk.volatility_annual)
    return {
        "alerts": [alert.code for alert in risk.alerts],
        "as_of": risk.as_of.isoformat(),
        "cash_eur": money_number(risk.cash_eur),
        "hhi": ratio_number(risk.hhi),
        "holdings": [
            {
                "market_value_eur": money_number(snapshot.market_value_eur),
                "ticker": snapshot.ticker,
                "weight": ratio_number(snapshot.weight),
            }
            for snapshot in risk.holdings
        ],
        "largest_ticker": risk.largest_ticker,
        "largest_weight": ratio_number(risk.largest_weight),
        "max_drawdown": ratio_number(risk.max_drawdown),
        "total_value_eur": money_number(risk.total_value_eur),
        "volatility_annual": volatility,
        "window_return": ratio_number(risk.window_return),
        "window_start": risk.window_start.isoformat(),
    }


def embed_facts(payload: dict[str, object]) -> str:
    body = json.dumps(payload, indent=2, sort_keys=True)
    return f"<!-- investment-signals:facts\n{body}\n-->"


def parse_facts(markdown: str) -> dict[str, object]:
    """Read the facts block back out of a brief."""

    match = _FACTS.search(markdown)
    if match is None:
        raise ValueError("brief is missing the facts block")
    loaded = json.loads(match.group(1))
    if not isinstance(loaded, dict):
        raise ValueError("facts block is not an object")
    return loaded


def _holdings_table(risk: RiskReport) -> list[str]:
    lines = [
        "| Ticker | Name | Shares | Price | Value | Weight | Unrealized |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for snapshot in risk.holdings:
        unrealized = "n/a"
        if snapshot.unrealized_return is not None:
            unrealized = f"{eur(snapshot.unrealized_pnl_eur)} ({pct(snapshot.unrealized_return)})"
        price = f"{snapshot.price:,.2f} {snapshot.currency}"
        cells = [
            snapshot.ticker,
            snapshot.name,
            _shares(snapshot.shares),
            price,
            eur(snapshot.market_value_eur),
            pct(snapshot.weight),
            unrealized,
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append(f"| | Cash | | | {eur(risk.cash_eur)} | {pct(_cash_weight(risk))} | |")
    lines.append(f"| | **Total** | | | **{eur(risk.total_value_eur)}** | | |")
    return lines


def _performance(risk: RiskReport, policy: PolicyRate) -> list[str]:
    lines = [
        f"- Holdings value: {eur(risk.holdings_value_eur)}",
        f"- Cash: {eur(risk.cash_eur)}",
        f"- Total value: {eur(risk.total_value_eur)}",
        (
            f"- Window price return ({risk.window_start.isoformat()} to "
            f"{risk.as_of.isoformat()}): {pct(risk.window_return)}"
        ),
        f"- {_policy_line(policy)}",
    ]
    return lines


def _risk_lines(risk: RiskReport) -> list[str]:
    volatility = (
        "not enough history" if risk.volatility_annual is None else pct(risk.volatility_annual)
    )
    return [
        f"- Annualized volatility: {volatility}",
        f"- Maximum drawdown: {pct(risk.max_drawdown)}",
        f"- Herfindahl-Hirschman index, including cash: {risk.hhi:.3f}",
        f"- Largest position: {risk.largest_ticker} at {pct(risk.largest_weight)}",
    ]


def _sector_table(risk: RiskReport) -> list[str]:
    if not risk.sector_weights:
        return ["No sector data."]
    lines = ["| Sector | Weight of invested capital |", "| --- | ---: |"]
    for sector, weight in risk.sector_weights:
        lines.append(f"| {sector} | {pct(weight)} |")
    return lines


def _fundamentals_table(fundamentals: list[Fundamentals], market_source: str) -> list[str]:
    lines = [
        "| Ticker | Sector | P/E | Dividend yield | Market cap |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for item in fundamentals:
        pe = "n/a" if item.trailing_pe is None else f"{item.trailing_pe:.1f}"
        dividend = "n/a" if item.dividend_yield is None else pct(item.dividend_yield)
        cap = "n/a" if item.market_cap is None else _market_cap(item.market_cap, item.currency)
        lines.append(f"| {item.ticker} | {item.sector} | {pe} | {dividend} | {cap} |")
    source = (
        "Example fixture values, not live quotes."
        if market_source == "fixture"
        else "Figures are passed through from the market adapter."
    )
    lines.extend(["", source])
    return lines


def _news(
    excerpts: list[tuple[str, str]],
    rejected: list[str],
    notes: SectionCommentary,
) -> list[str]:
    lines: list[str] = []
    if excerpts:
        lines.append("### Retrieved excerpts")
        lines.append("")
        for source, text in excerpts:
            lines.append(f"#### {source}")
            lines.append("")
            lines.append(f"> {text}")
            lines.append("")
    else:
        lines.append("No documents were supplied.")
        lines.append("")
    if rejected:
        names = ", ".join(rejected)
        lines.append(f"Dropped for an instruction-override phrase: {names}.")
        lines.append("")
    lines.extend([f"**{notes.headline}**", ""])
    lines.extend(_paragraphs(notes.paragraphs))
    return lines


def _method(risk: RiskReport, market_source: str, guardrail_notes: list[str]) -> list[str]:
    lines = [
        "Share counts are held constant across the window, so the return is a price",
        "return of the current portfolio, not a time-weighted return. Volatility is",
        "the sample standard deviation of daily euro-value changes, annualized with",
        "a 252-day year. Drawdown is the worst peak-to-trough move of that value.",
        "The Herfindahl-Hirschman index includes cash. Sector weights do not.",
        "Commentary was drafted by the model and kept only when it contained no digits.",
        f"Market data source: {market_source}.",
        f"Generated by investment-signals {__version__}.",
    ]
    if market_source == "fixture":
        lines.append("Fixture prices and the policy rate are example values for offline runs.")
    if guardrail_notes:
        lines.append("Guardrail: " + " ".join(guardrail_notes))
    lines.append(f"Window length: {(risk.as_of - risk.window_start).days} calendar days.")
    return lines


def _policy_line(policy: PolicyRate) -> str:
    if policy.rate is None or policy.as_of is None:
        return f"Policy rate: not available ({policy.source})."
    text = f"{policy.name}: {pct(policy.rate)} as of {policy.as_of.isoformat()} ({policy.source})."
    if policy.source == "fixture":
        text += " Example value, not a live ECB quote."
    return text


def _cash_weight(risk: RiskReport) -> float:
    if risk.total_value_eur == 0:
        return 0.0
    return risk.cash_eur / risk.total_value_eur


def _market_cap(value: float, currency: str) -> str:
    if value >= 1_000_000_000_000:
        return f"{value / 1_000_000_000_000:.1f} tn {currency}"
    return f"{value / 1_000_000_000:.1f} bn {currency}"


def _paragraphs(items: list[str]) -> list[str]:
    lines: list[str] = []
    for item in items:
        lines.extend([item, ""])
    return lines


def _shares(value: float) -> str:
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")
