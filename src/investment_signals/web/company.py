"""What a page tells about a company: facts, the source's description, and links out."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from investment_signals.plugins.investing.profile import Profile


@dataclass(frozen=True)
class CompanyCard:
    facts: tuple[tuple[str, str], ...]
    summary: str
    website: str
    website_label: str
    quote_url: str


def company_card(profile: Profile, quote_ticker: str = "") -> CompanyCard:
    """Format a profile. ``quote_ticker`` is empty when Yahoo Finance has no page for the name."""

    place = ", ".join(part for part in (profile.city, profile.country) if part)
    size, dividend = profile.market_cap, profile.dividend_yield
    facts = (
        ("Sector", profile.sector),
        ("Industry", profile.industry),
        ("Country", place),
        ("Employees", "" if profile.employees is None else f"{profile.employees:,}"),
        ("Market value", "" if size is None else large_amount(size, profile.currency)),
        ("Dividend yield", "" if dividend is None else f"{dividend * 100:.1f}%"),
        ("Exchange", profile.exchange),
        ("Currency", profile.currency),
    )
    host = urlsplit(profile.website).hostname or ""
    page = f"https://finance.yahoo.com/quote/{quote(quote_ticker, safe='')}"
    return CompanyCard(
        facts=tuple((label, text) for label, text in facts if text),
        summary=profile.summary,
        website=profile.website,
        website_label=host.removeprefix("www."),
        quote_url=page if quote_ticker else "",
    )


def large_amount(value: float, currency: str) -> str:
    """A market value in words, such as 2.6 billion EUR."""

    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if value >= size:
            return f"{value / size:,.1f} {word} {currency}".strip()
    return f"{value:,.0f} {currency}".strip()
