"""Render the weekly brief. Tables and alerts come from the risk report.

The model contributes only the summary, the section notes, and the action
list. Those strings have already passed the figure guardrail.
"""

import json
import re
from decimal import Decimal

from investment_signals import __version__
from investment_signals.core.citations import Claim, Source, markdown_line
from investment_signals.plugins.investing.company_dates import event_day, event_label
from investment_signals.plugins.investing.company_feed import (
    AHEAD_DAYS,
    RECENT_DAYS,
    CompanyFeed,
)
from investment_signals.plugins.investing.format import eur, money_number, pct, ratio_number
from investment_signals.plugins.investing.models import (
    CoordinatorDraft,
    Fundamentals,
    PolicyRate,
    RiskReport,
    SectionCommentary,
)
from investment_signals.plugins.investing.tax_view import TaxView
from investment_signals.plugins.investing.watchlist import WatchSnapshot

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
    tax_notes: SectionCommentary,
    tax: TaxView,
    coordinator: CoordinatorDraft,
    excerpts: list[tuple[str, str]],
    rejected_documents: list[str],
    guardrail_notes: list[str],
    sources: dict[str, Source],
    skipped_tickers: list[str] | None = None,
    watchlist: list[WatchSnapshot] | None = None,
    watch_notes: SectionCommentary | None = None,
    company_feed: CompanyFeed | None = None,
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
    lines.extend(_claims(coordinator.summary, sources))
    lines.extend(["Reading order:", ""])
    lines.extend(f"- {item}" for item in coordinator.actions)
    lines.extend(["", "## Alerts", ""])
    if risk.alerts:
        for alert in risk.alerts:
            lines.append(f"- **{alert.severity}** `{alert.code}`: {alert.message}")
    else:
        lines.append("No rule fired on this portfolio.")
    lines.extend(["", "## Holdings", ""])
    lines.extend(_holdings_table(risk))
    lines.extend(["", "## Performance", ""])
    lines.extend(_performance(risk, policy))
    lines.extend(["", "### Data notes", "", f"**{data_notes.headline}**", ""])
    lines.extend(_claims(data_notes.paragraphs, sources))
    lines.extend(["", "### Fundamentals", ""])
    lines.extend(_fundamentals_table(fundamentals, market_source))
    lines.extend(["", "## Risk", ""])
    lines.extend(_risk_lines(risk))
    lines.extend(["", "### Sector weights", ""])
    lines.extend(_sector_table(risk))
    lines.extend(["", "### Country weights", ""])
    lines.extend(_country_table(risk))
    lines.extend(["", "### Risk notes", "", f"**{risk_notes.headline}**", ""])
    lines.extend(_claims(risk_notes.paragraphs, sources))
    lines.extend(["", "## Tax", ""])
    lines.extend(_tax_section(tax, tax_notes, sources))
    if company_feed is not None:
        lines.extend(["", "## Calendar and releases", ""])
        lines.extend(_company_feed(company_feed))
    lines.extend(["", "## News", ""])
    lines.extend(_news(excerpts, rejected_documents, news_notes, sources))
    if watch_notes is not None:
        lines.extend(["", "## Watchlist", ""])
        lines.extend(_watchlist_section(watchlist or [], watch_notes, sources))
    lines.extend(["", "## Method", ""])
    lines.extend(_method(risk, market_source, guardrail_notes, skipped_tickers or []))
    if watch_notes is not None:
        lines.append(
            "Watchlist prices, day and period changes, and fundamentals were computed in code."
        )
        lines.append("The watchlist note does not restate those figures.")
    if company_feed is not None:
        lines.append(
            "Company dates come from the market source, and releases from the saved feeds."
        )
        lines.append("Code copied the dates, titles, and sources. An estimate is the source's own.")
    lines.extend(["", embed_facts(facts_payload(risk, tax)), ""])
    return "\n".join(lines)


def facts_payload(risk: RiskReport, tax: TaxView | None = None) -> dict[str, object]:
    """Figures a test can compare with an independent calculation."""

    volatility = None if risk.volatility_annual is None else ratio_number(risk.volatility_annual)
    payload: dict[str, object] = {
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
    if tax is not None:
        payload["tax"] = {
            "closure_loss_eur": _json_money(tax.closure_loss_eur),
            "foreign_credit_eur": _json_money(tax.foreign_credit_eur),
            "harvest": [
                {"deductible": hint.deductible, "ticker": hint.ticker} for hint in tax.hints
            ],
            "has_transactions": tax.has_transactions,
            "losses_nondeductible": tax.losses_nondeductible,
            "realized_gains_eur": _json_money(tax.realized_gains_eur),
            "realized_losses_eur": _json_money(tax.realized_losses_eur),
            "small_sales_exemption": tax.exemption,
            "small_sales_headroom_eur": _json_money(tax.headroom_eur),
            "tax_after_credit_eur": _json_money(tax.tax_after_credit_eur),
            "taxable_income_eur": _json_money(tax.taxable_income_eur),
            "year": tax.year,
        }
    return payload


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
    lines = [
        "Funds are split into their own sectors when an allocation is known.",
        "",
        "| Sector | Weight of invested capital |",
        "| --- | ---: |",
    ]
    for sector, weight in risk.sector_weights:
        lines.append(f"| {sector} | {pct(weight)} |")
    return lines


def _country_table(risk: RiskReport) -> list[str]:
    if not risk.country_weights:
        return ["No country data."]
    lines = [
        "Funds are split by country when an allocation is known. A missing country is Unknown.",
        "",
        "| Country | Weight of invested capital |",
        "| --- | ---: |",
    ]
    for country, weight in risk.country_weights:
        lines.append(f"| {country} | {pct(weight)} |")
    return lines


def _fundamentals_table(fundamentals: list[Fundamentals], market_source: str) -> list[str]:
    lines = [
        "| Ticker | Sector | P/E | Dividend yield | Market cap |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for item in fundamentals:
        pe = "" if item.trailing_pe is None else f"{item.trailing_pe:.1f}"
        dividend = "" if item.dividend_yield is None else pct(item.dividend_yield)
        cap = "" if item.market_cap is None else _market_cap(item.market_cap, item.currency)
        lines.append(f"| {item.ticker} | {item.sector} | {pe} | {dividend} | {cap} |")
    source = (
        "Example fixture values, not live quotes."
        if market_source == "fixture"
        else "Figures are passed through from the market adapter."
    )
    lines.extend(["", source])
    return lines


def _tax_section(tax: TaxView, notes: SectionCommentary, sources: dict[str, Source]) -> list[str]:
    lines = [
        f"Tax year {tax.year}. {tax.disclaimer}",
        "",
    ]
    for warning in tax.account_warnings:
        lines.append(f"- Warning: {warning}")
    if tax.account_warnings:
        lines.append("")
    if not tax.has_transactions:
        lines.append(
            "No transaction file was supplied. Realized gains and the tax estimate "
            "are omitted. Unrealized results below use the portfolio file."
        )
        lines.append("")
    else:
        lines.extend(
            [
                f"- Realized gains: {_dec(tax.realized_gains_eur)}",
                f"- Realized losses: {_dec(tax.realized_losses_eur)}",
                f"- Taxable capital income after exemptions and loss relief: "
                f"{_dec(tax.taxable_income_eur)}",
                (
                    f"- Tax at 30 percent on {_dec(tax.basic_base_eur)}: "
                    f"{_dec(tax.tax_on_basic_eur)}"
                ),
                (
                    f"- Tax at 34 percent on {_dec(tax.surtax_base_eur)}: "
                    f"{_dec(tax.tax_on_surtax_eur)}"
                ),
                f"- Estimated tax before foreign credit: {_dec(tax.tax_before_credit_eur)}",
                f"- Foreign tax credit: {_dec(tax.foreign_credit_eur)}",
                f"- Estimated tax after credit: {_dec(tax.tax_after_credit_eur)}",
                "",
            ]
        )
        if tax.lots:
            lines.extend(
                [
                    "### Cost method by sale lot",
                    "",
                    "The chosen column is the larger deduction. It is the lower taxable gain.",
                    "",
                    "| Sold | Ticker | Acquired | Proceeds | Actual | Deemed | Chosen | Gain |",
                    "| --- | --- | --- | ---: | ---: | ---: | --- | ---: |",
                ]
            )
            for lot in tax.lots:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            lot.sold_on.isoformat(),
                            lot.ticker,
                            lot.acquired_on.isoformat(),
                            _dec(lot.proceeds_eur),
                            _dec(lot.actual_deduction_eur),
                            _dec(lot.deemed_deduction_eur),
                            lot.method,
                            _dec(lot.gain_eur),
                        ]
                    )
                    + " |"
                )
            lines.append("")
    lines.append(
        f"- Selling prices in the file: {_dec(tax.proceeds_eur)}. "
        f"Small-sales headroom: {_dec(tax.headroom_eur)}."
    )
    if tax.exemption and tax.losses_nondeductible:
        lines.append(
            "- Gains are not taxed, and share-sale losses are not deductible: "
            "selling prices and acquisition costs are both at most 1,000.00 EUR."
        )
    elif tax.exemption and tax.realized_losses_eur > 0:
        lines.append(
            "- Gains are not taxed because selling prices are at most 1,000.00 EUR. "
            "The loss stays deductible because acquisition costs exceed that amount, "
            "and it is not netted against the exempt gain."
        )
    elif tax.exemption:
        lines.append("- Gains are not taxed because selling prices are at most 1,000.00 EUR.")
    elif tax.has_transactions:
        lines.append("- The small-sales exemption does not apply. Headroom is used up.")
    if tax.closure_loss_eur > 0:
        lines.append(
            f"- Equity-savings closure loss: {_dec(tax.closure_loss_eur)}. "
            "It is outside the 1,000 euro disposal rule."
        )
    lines.extend(["", "### Unrealized results", ""])
    lines.extend(
        [
            "| Ticker | Cost basis | Market value | Unrealized |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for line in tax.unrealized:
        lines.append(
            f"| {line.ticker} | {eur(line.cost_basis_eur)} | {eur(line.market_value_eur)} | "
            f"{eur(line.unrealized_eur)} |"
        )
    lines.extend(["", "### Loss-harvest notes", ""])
    if tax.hints:
        lines.extend(f"- {hint.message}" for hint in tax.hints)
    else:
        lines.append("No position is below its cost basis.")
    lines.extend(["", "### Tax notes", "", f"**{notes.headline}**", ""])
    lines.extend(_claims(notes.paragraphs, sources))
    lines.append("### What this section does not settle")
    lines.append("")
    lines.extend(f"- {item}" for item in tax.limitations)
    return lines


def _watchlist_section(
    rows: list[WatchSnapshot], notes: SectionCommentary, sources: dict[str, Source]
) -> list[str]:
    lines: list[str] = []
    if not rows:
        lines.extend(["The watchlist is empty.", ""])
    else:
        lines.extend(
            [
                "| Ticker | Price | Day | Period | Target | Versus target | Sector | P/E | Yield |",
                "| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |",
            ]
        )
        for row in rows:
            price = "" if row.price is None else f"{row.price:,.2f} {row.currency}"
            target = "" if row.target_price is None else f"{row.target_price:,.2f}"
            lines.append(
                "| "
                + " | ".join(
                    [
                        row.ticker,
                        price or row.error,
                        "" if row.day_change is None else pct(row.day_change),
                        "" if row.period_change is None else pct(row.period_change),
                        target,
                        "" if row.versus_target is None else pct(row.versus_target),
                        row.sector,
                        "" if row.trailing_pe is None else f"{row.trailing_pe:.1f}",
                        "" if row.dividend_yield is None else pct(row.dividend_yield),
                    ]
                )
                + " |"
            )
        lines.append("")
    lines.extend([f"**{notes.headline}**", ""])
    lines.extend(_claims(notes.paragraphs, sources))
    return lines


def _company_feed(feed: CompanyFeed) -> list[str]:
    lines = [f"### Coming dates, next {AHEAD_DAYS} days", ""]
    if feed.events:
        lines.extend(
            ["| Date | Ticker | Company | Event | Source |", "| --- | --- | --- | --- | --- |"]
        )
        for event in feed.events:
            checked = f"{event.source}, {event.as_of}" if event.as_of else event.source
            lines.append(
                _row(event_day(event), event.ticker, event.name, event_label(event), checked)
            )
    else:
        lines.append("The market source has no coming date for these companies.")
    if feed.undated:
        lines.extend(["", f"No coming date is known for: {_cell(', '.join(feed.undated))}."])
    lines.extend(["", f"### Releases, last {RECENT_DAYS} days", ""])
    if feed.releases:
        lines.extend(
            ["| Date | Ticker | Company | Release | Source |", "| --- | --- | --- | --- | --- |"]
        )
        for item in feed.releases:
            day = "" if item.release.day is None else item.release.day.isoformat()
            lines.append(_row(day, item.ticker, item.name, item.release.title, item.source))
    elif feed.feeds:
        lines.append("The saved feeds have no release from these days.")
    elif not feed.problem:
        lines.append("No company feed is saved. The Calendar page takes their addresses.")
    if feed.problem:
        lines.append(f"The company feeds were not read. {_cell(feed.problem)}")
    if feed.failed:
        lines.append("")
        lines.extend(
            f"- The feed of {_cell(ticker)} was not read. {_cell(reason)}"
            for ticker, reason in feed.failed
        )
    return lines


def _row(*cells: str) -> str:
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def _cell(text: str) -> str:
    """Text from outside as plain words, so it cannot add a cell, a link, or a comment."""

    plain = " ".join(text.split()).replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", plain)


def _news(
    excerpts: list[tuple[str, str]],
    rejected: list[str],
    notes: SectionCommentary,
    sources: dict[str, Source],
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
    lines.extend(_claims(notes.paragraphs, sources))
    return lines


def _method(
    risk: RiskReport,
    market_source: str,
    guardrail_notes: list[str],
    skipped_tickers: list[str],
) -> list[str]:
    lines = [
        "Share counts are held constant across the window, so the return is a price",
        "return of the current portfolio, not a time-weighted return. Volatility is",
        "the sample standard deviation of daily euro-value changes, annualized with",
        "a 252-day year. Drawdown is the worst peak-to-trough move of that value.",
        "The Herfindahl-Hirschman index includes cash. Sector weights do not.",
        "Tax figures come from fi_tax and from the portfolio mark-to-market.",
        "Fund and ETF profit distributions are fully taxable capital income.",
        "The 85 percent listed-dividend fraction is not applied to them.",
        "A holding with only a manual euro price is included at that price on",
        "every day of the market window. It is not a traded price history.",
        "An ETF or fund on an equity savings account is not a permitted holding.",
        "A sale or distribution there is still an internal account event.",
        "The library does not model the provider closing that account.",
        "Commentary was drafted by the model and kept only when it contained no figures",
        "and each paragraph had a source from this brief. Code made the links.",
        "Volatility uses only days on which every price and FX series traded.",
        f"Market data source: {market_source}.",
        f"Generated by investment-signals {__version__}.",
    ]
    if market_source == "fixture":
        lines.append("Fixture prices and the policy rate are example values for offline runs.")
    if skipped_tickers:
        names = ", ".join(skipped_tickers)
        lines.append(f"No market price for: {names}. Those positions are left out of the figures.")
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


def _dec(value: Decimal) -> str:
    return f"{value:,.2f} EUR"


def _json_money(value: Decimal) -> float:
    return float(f"{value:.2f}")


def _claims(claims: list[Claim], sources: dict[str, Source]) -> list[str]:
    """Each paragraph on one line, and under it the links that code made from its sources."""

    lines: list[str] = []
    for claim in claims:
        # The model cannot write a link, or a line that looks like the one from code.
        text = " ".join(claim.text.split()).replace("[", "(").replace("]", ")")
        lines.extend([text, ""])
        line = markdown_line(claim, sources)
        if line:
            lines.extend([line, ""])
    return lines


def _shares(value: float) -> str:
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")
