"""The Targets page: target weights, and where a new sum would go. No network call."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from investment_signals.plugins.investing.lookthrough import (
    SECTORS,
    portfolio_exposure,
    sector_name,
)
from investment_signals.plugins.investing.manual_prices import (
    euro_mark,
    load_manual_prices,
    manual_prices_path,
)
from investment_signals.plugins.investing.market import MarketData, MarketDataError
from investment_signals.plugins.investing.models import Holding, HoldingSnapshot
from investment_signals.plugins.investing.portfolio import PortfolioError
from investment_signals.plugins.investing.profile import Profile
from investment_signals.plugins.investing.risk import RiskError
from investment_signals.plugins.investing.targets import (
    COMPANY,
    SECTOR,
    Division,
    Position,
    TargetError,
    Targets,
    divide,
    load_targets,
    read_amount,
    read_percent,
    save_targets,
)
from investment_signals.plugins.investing.watchlist import WatchlistError, load_watchlist
from investment_signals.web.format import money
from investment_signals.web.paths import WebPaths, targets_path
from investment_signals.web.prices_page import MAX_PRICE_AGE_DAYS, currency_note, last_close
from investment_signals.web.snapshot import (
    MINOR_UNITS,
    dashboard_market,
    marked_holdings,
    open_market,
    unit_prices,
)


@dataclass(frozen=True)
class TargetRow:
    """One holding, watchlist name, or sector. ``target`` is what the field shows."""

    key: str
    name: str
    note: str
    value: str
    weight: str
    target: str
    editable: bool
    price: str
    source: str
    day: str


@dataclass(frozen=True)
class MoneyRow:
    key: str
    name: str
    money: str
    share: str
    units: str
    price: str
    source: str
    day: str
    before: str
    after: str
    target: str


@dataclass(frozen=True)
class Plan:
    """The answer of the calculator, in words and rows."""

    summary: str
    rows: tuple[MoneyRow, ...]
    left_over: str
    at_target: str


@dataclass(frozen=True)
class TargetsPage:
    by: str
    amount: str
    rows: tuple[TargetRow, ...]
    total: str = ""
    sum_line: str = ""
    sum_off: bool = False
    has_targets: bool = False
    warnings: tuple[str, ...] = ()
    price_line: str = ""
    plan: Plan | None = None
    amount_error: str = ""
    error: str = ""


@dataclass(frozen=True)
class _Item:
    """A row before it is formatted. ``value`` is None when there is no price."""

    key: str
    name: str = ""
    note: str = ""
    value: Decimal | None = None
    price: str = ""
    source: str = ""
    day: str = ""
    unit_eur: Decimal | None = None
    whole_units: bool = True


def group_of(text: str) -> str:
    return SECTOR if text == SECTOR else COMPANY


def load_targets_page(
    paths: WebPaths,
    by: str = COMPANY,
    amount: str = "",
    *,
    typed: Mapping[str, str] | None = None,
    today: date | None = None,
) -> TargetsPage:
    """Current weights beside the targets. ``typed`` is a refused form, shown again."""

    group = group_of(by)
    now = today or date.today()
    try:
        saved = load_targets(targets_path(paths))
        items, unpriced = _companies(paths, saved, now)
    except (TargetError, PortfolioError, WatchlistError, MarketDataError, RiskError) as exc:
        return TargetsPage(group, amount, (), error=str(exc))
    held = [item for item in items if item.value]
    if group == SECTOR:
        items = _sectors(paths, saved)
    targets = saved.of(group)
    total = sum((item.value for item in items if item.value is not None), Decimal(0))
    warnings = []
    if unpriced:
        warnings.append(
            f"No price for {', '.join(unpriced)}, so the weights and the calculation "
            "do not include that value. Add the price on the Prices page."
        )
    plan = None
    amount_error = ""
    if amount.strip():
        try:
            division = divide(
                [Position(item.key, item.value) for item in items], targets, read_amount(amount)
            )
            plan = _plan(division, {item.key: item for item in items}, group)
            if division.left_out:
                warnings.append(
                    f"Targets left out of the calculation: {', '.join(division.left_out)}. The "
                    "reason is on the row below. The other targets share the whole in their "
                    "own proportions."
                )
        except TargetError as exc:
            amount_error = str(exc)
    sum_line, sum_off = _sum_line(targets)
    fields = {key: text for key, text in typed.items()} if typed is not None else None
    return TargetsPage(
        by=group,
        amount=amount.strip(),
        rows=tuple(_row(item, total, targets, fields) for item in items),
        total=money(float(total)),
        sum_line=sum_line,
        sum_off=sum_off,
        has_targets=bool(targets),
        warnings=tuple(warnings),
        price_line=_price_line(held),
        plan=plan,
        amount_error=amount_error,
    )


def save_target_form(path: Path, by: str, keys: Sequence[str], values: Sequence[str]) -> None:
    """Save every field of the form, or none of them."""

    changes: dict[str, Decimal | None] = {}
    errors = []
    for key, text in zip(keys, values, strict=True):
        try:
            changes[key] = read_percent(text)
        except TargetError as exc:
            errors.append(f"{key}: {exc}.")
    if errors:
        raise TargetError("Nothing was saved. " + " ".join(errors))
    save_targets(path, group_of(by), changes)


def _companies(paths: WebPaths, saved: Targets, now: date) -> tuple[list[_Item], list[str]]:
    portfolio, risk, unpriced = marked_holdings(paths)
    market = open_market(paths)
    label = "Yahoo Finance" if dashboard_market(paths) == "yfinance" else "Example prices"
    book = load_manual_prices(manual_prices_path(paths.portfolio_path))
    units = unit_prices(risk)
    snapshots = risk.holdings if risk is not None else ()
    values = {item.ticker: Decimal(str(item.market_value_eur)) for item in snapshots}
    items = []
    for holding in portfolio.holdings:
        if holding.ticker not in values:
            items.append(_Item(holding.ticker, holding.name, "No price."))
            continue
        close = last_close(market, holding.ticker)
        mark = euro_mark(holding, book)
        price, source, day, note = "", "", "", ""
        if close is not None:
            price, source = money(close[1], code=holding.currency), label
            day = close[0].isoformat()
            note = currency_note(market, holding)
        elif mark is not None:
            price, source, day = money(mark[1]), "Manual", mark[0].isoformat()
            if now - mark[0] > timedelta(days=MAX_PRICE_AGE_DAYS):
                note = f"The manual price is more than {MAX_PRICE_AGE_DAYS} days old."
        items.append(
            _Item(
                key=holding.ticker,
                name=holding.name,
                note=note,
                value=values[holding.ticker],
                price=price,
                source=source,
                day=day,
                unit_eur=units.get(holding.ticker),
                whole_units=holding.instrument != "fund",
            )
        )
    items.sort(key=lambda item: item.value or Decimal(0), reverse=True)
    known = {item.key for item in items}
    for watched in load_watchlist(paths.watchlist_path):
        if watched.ticker not in known:
            known.add(watched.ticker)
            items.append(_watched(market, watched.ticker, label))
    items.extend(
        _Item(key, note="Not in your holdings or on the watchlist.")
        for key in saved.companies
        if key not in known
    )
    return items, unpriced


def _watched(market: MarketData, ticker: str, label: str) -> _Item:
    """A name not owned yet. Its value is zero, so a target makes it a new purchase."""

    facts = market.fundamentals(ticker)
    name = facts.name if facts.name != ticker else ""
    close = last_close(market, ticker)
    if close is None:
        return _Item(ticker, name, "On the watchlist. No price.")
    note, price, unit = "On the watchlist.", "", None
    # The ratios fall back to a default currency. The profile leaves a missing one empty.
    reader = getattr(market, "profile", None)
    profile = reader(ticker) if callable(reader) else None
    currency = profile.currency if isinstance(profile, Profile) else ""
    if not currency:
        note = "On the watchlist. The currency of the price is not known yet."
    elif currency in MINOR_UNITS:
        # Yahoo quotes London in pence and Johannesburg in cents, a hundredth of the name.
        note = (
            "On the watchlist. The currency unit of the price is not certain, so it is not shown."
        )
    else:
        price = money(close[1], code=currency)
        rate = _euro_rate(market, currency)
        if rate is None:
            note = f"On the watchlist. No euro rate for {currency} is saved yet."
        else:
            unit = Decimal(str(close[1])) * rate
    return _Item(
        key=ticker,
        name=name,
        note=note,
        value=Decimal(0),
        price=price,
        source=label,
        day=close[0].isoformat(),
        unit_eur=unit,
    )


def _euro_rate(market: MarketData, currency: str) -> Decimal | None:
    if currency == "EUR":
        return Decimal(1)
    try:
        bars = market.fx(currency)
    except MarketDataError:
        return None
    return Decimal(str(bars[-1].eur_per_unit)) if bars else None


def _sectors(paths: WebPaths, saved: Targets) -> list[_Item]:
    """Each sector with the holdings in it. A fund with a known split is opened."""

    portfolio, risk, _unpriced = marked_holdings(paths)
    market = open_market(paths)
    holdings = {item.ticker: item for item in portfolio.holdings}
    inside: dict[str, dict[str, Decimal]] = {}
    for snapshot in risk.holdings if risk is not None else ():
        for name, weight in _split(snapshot, holdings[snapshot.ticker], market):
            part = Decimal(str(snapshot.market_value_eur)) * Decimal(str(weight))
            row = inside.setdefault(sector_name(name) or "Unknown", {})
            row[snapshot.ticker] = row.get(snapshot.ticker, Decimal(0)) + part
    items = [
        _Item(name, note=", ".join(tickers), value=sum(tickers.values(), Decimal(0)))
        for name, tickers in inside.items()
    ]
    items.sort(key=lambda item: item.value or Decimal(0), reverse=True)
    others = dict.fromkeys([*saved.sectors, *SECTORS])
    items.extend(
        _Item(name, note="No holdings.", value=Decimal(0)) for name in others if name not in inside
    )
    return items


def _split(
    snapshot: HoldingSnapshot, holding: Holding, market: MarketData
) -> tuple[tuple[str, float], ...]:
    """The sectors of one holding, by the same rule as the dashboard's exposure."""

    alone = {snapshot.ticker: snapshot.sector}
    return portfolio_exposure([snapshot], [holding], alone, market).sectors


def _row(
    item: _Item,
    total: Decimal,
    targets: Mapping[str, Decimal],
    typed: Mapping[str, str] | None,
) -> TargetRow:
    target = targets.get(item.key)
    shown = "" if target is None else _number(target)
    priced = item.value is not None
    return TargetRow(
        key=item.key,
        name=item.name if item.name != item.key else "",
        note=item.note,
        value=money(float(item.value)) if item.value is not None else "",
        weight=_percent(item.value / total * 100) if item.value is not None and total > 0 else "",
        target=typed.get(item.key, shown) if typed is not None else shown,
        editable=item.key != "Unknown",
        price=item.price if priced else "",
        source=item.source,
        day=item.day,
    )


def _plan(division: Division, items: Mapping[str, _Item], group: str) -> Plan:
    rows = []
    for part in sorted(division.parts, key=lambda part: part.money, reverse=True):
        if part.money <= 0:
            continue
        item = items[part.key]
        rows.append(
            MoneyRow(
                key=part.key,
                name=item.name if item.name != item.key else item.note if group == SECTOR else "",
                money=money(float(part.money)),
                share=_percent(part.money / division.amount * 100),
                units=_units(part.money, item),
                price=item.price,
                source=item.source,
                day=item.day,
                before="" if part.before is None else _percent(part.before),
                after=_percent(part.after),
                target=_percent(part.target),
            )
        )
    used = division.amount - division.left_over
    count = len(rows)
    what = "sector" if group == SECTOR else "name"
    summary = (
        f"{money(float(used))} goes to {count} {what if count == 1 else what + 's'} below target."
        if rows
        else "Nothing with a target and a price is below it, so no money is divided."
    )
    left = ""
    if division.left_over > 0 and rows:
        left = (
            f"{money(float(division.left_over))} is left over, because every {what} with a "
            "target would then be at it."
        )
    full = [part.key for part in division.parts if part.money <= 0]
    at_target = f"At or above target, so no new money: {', '.join(full)}." if full else ""
    return Plan(summary, tuple(rows), left, at_target)


def _units(part: Decimal, item: _Item) -> str:
    if item.unit_eur is None or item.unit_eur <= 0:
        return ""
    units = part / item.unit_eur
    if not item.whole_units:
        return f"{units.quantize(Decimal('0.01'), rounding=ROUND_DOWN):,}"
    whole = int(units)
    return f"{whole:,}" if whole else "Less than 1"


def _sum_line(targets: Mapping[str, Decimal]) -> tuple[str, bool]:
    if not targets:
        return "No targets yet.", False
    total = sum(targets.values(), Decimal(0))
    line = f"The saved targets add up to {_number(total)}%."
    if total < 100:
        return f"{line} {_number(100 - total)}% has no target.", True
    if total > 100:
        return f"{line} That is {_number(total - 100)}% too much.", True
    return line, False


def _price_line(items: Sequence[_Item]) -> str:
    """Where the prices behind the weights come from, and how old they are."""

    days: dict[str, list[str]] = {}
    for item in items:
        if item.source and item.day:
            days.setdefault(item.source, []).append(item.day)
    parts = [
        f"{source}, {min(found)}" + (f" to {max(found)}" if min(found) != max(found) else "")
        for source, found in days.items()
    ]
    return f"Prices: {'; '.join(parts)}." if parts else ""


def _number(value: Decimal) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _percent(value: Decimal) -> str:
    return f"{value:.1f}%"
