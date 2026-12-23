"""Checks of the saved data: prices, currency rates, dividends, holdings, and trades.

Each rule is a named Pandera check on a table. The rules only read. A finding is
a reason to look, and nothing is repaired or left out because of one.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import pandas as pd
import pandera.pandas as pa

from fi_tax.models import Transaction
from investment_signals.plugins.investing.models import Bar, FxBar
from investment_signals.plugins.investing.total_return import PriceHistory

ERROR = "error"
WARNING = "warning"

# Exchanges close for a few days at Easter and at the turn of the year, never for this long.
MAX_GAP_DAYS = 7
PRICE_JUMP = 0.25
RATE_JUMP = 0.05
LARGE_DIVIDEND = 0.15
TRADE_RATE_OFF = 0.05
TRADE_PRICE_OFF = 0.30
# A manual fund price is expected once a month, as on the Prices page.
MANUAL_DAYS = 31


@dataclass(frozen=True)
class Rule:
    id: str
    area: str
    severity: str
    title: str
    why: str


RULES: tuple[Rule, ...] = (
    Rule(
        "price-positive",
        "Prices",
        ERROR,
        "A close is above zero",
        "A zero or negative close stops the calculation of the whole portfolio.",
    ),
    Rule(
        "price-duplicate",
        "Prices",
        ERROR,
        "One close for each day",
        "Only the last of two closes on one day is used.",
    ),
    Rule(
        "price-gap",
        "Prices",
        WARNING,
        f"No gap over {MAX_GAP_DAYS} days",
        "The last known close is used for the missing days.",
    ),
    Rule(
        "price-jump",
        "Prices",
        WARNING,
        f"No change over {PRICE_JUMP:.0%} between two closes",
        "It can be real news, a split that was not adjusted, or a wrong price.",
    ),
    Rule(
        "price-missing",
        "Holdings",
        ERROR,
        "Every holding has a price",
        "A holding without a price is left out of the total value.",
    ),
    Rule(
        "price-old",
        "Holdings",
        ERROR,
        f"The latest close is at most {MAX_GAP_DAYS} days old",
        "The portfolio is valued on the last day that every holding has a price for, "
        "so one old price holds the whole value back.",
    ),
    Rule(
        "manual-old",
        "Holdings",
        WARNING,
        f"A manual price is at most {MANUAL_DAYS} days old",
        "The value of the holding stays at the old price.",
    ),
    Rule(
        "currency-differs",
        "Holdings",
        ERROR,
        "The holding has the currency of its price",
        "The price would be converted with the wrong rate.",
    ),
    Rule(
        "rate-missing",
        "Currencies",
        ERROR,
        "Every currency has a euro rate",
        "A holding in that currency cannot be valued in euros.",
    ),
    Rule(
        "rate-old",
        "Currencies",
        ERROR,
        f"The latest rate is at most {MAX_GAP_DAYS} days old",
        "An old rate holds the whole value back, as an old price does.",
    ),
    Rule(
        "rate-positive",
        "Currencies",
        ERROR,
        "A rate is above zero",
        "A zero or negative rate stops the calculation of the whole portfolio.",
    ),
    Rule(
        "rate-gap",
        "Currencies",
        WARNING,
        f"No gap over {MAX_GAP_DAYS} days",
        "The last known rate is used for the missing days.",
    ),
    Rule(
        "rate-jump",
        "Currencies",
        WARNING,
        f"No change over {RATE_JUMP:.0%} between two rates",
        "Large currencies move this much in a day very rarely.",
    ),
    Rule(
        "dividend-positive",
        "Dividends",
        ERROR,
        "A dividend is above zero",
        "It would lower the total return.",
    ),
    Rule(
        "dividend-duplicate",
        "Dividends",
        ERROR,
        "One dividend for each day",
        "The same dividend would count twice in the total return.",
    ),
    Rule(
        "dividend-large",
        "Dividends",
        WARNING,
        f"A dividend is at most {LARGE_DIVIDEND:.0%} of the price",
        "It can be an extra dividend, or an amount in the wrong unit.",
    ),
    Rule(
        "trade-file",
        "Trades",
        ERROR,
        "The transactions file can be read",
        "Tax and total return need it.",
    ),
    Rule(
        "trade-future",
        "Trades",
        ERROR,
        "No trade is in the future",
        "It would already count in the holdings and in tax.",
    ),
    Rule(
        "trade-duplicate",
        "Trades",
        WARNING,
        "No two rows are alike",
        "An order can be filled in equal parts, but a row can also be imported twice.",
    ),
    Rule(
        "trade-euro-rate",
        "Trades",
        ERROR,
        "A trade in euros has the rate 1",
        "Another rate changes its cost and its tax.",
    ),
    Rule(
        "trade-rate",
        "Trades",
        WARNING,
        f"The rate of a trade is within {TRADE_RATE_OFF:.0%} of that day's rate",
        "A rate the wrong way round is a common mistake.",
    ),
    Rule(
        "trade-price",
        "Trades",
        WARNING,
        f"The price of a trade is within {TRADE_PRICE_OFF:.0%} of that day's close",
        "It can be a wrong price, a wrong currency, or a split.",
    ),
)
_BY_ID = {rule.id: rule for rule in RULES}


@dataclass(frozen=True)
class HeldData:
    """What the checks need to know about one holding."""

    ticker: str
    currency: str
    quoted: str = ""  # The currency of the price source, empty when it does not say.
    manual_day: date | None = None


@dataclass(frozen=True)
class CheckedData:
    """Everything the rules look at. ``today`` is the day the data should reach."""

    today: date
    prices: Mapping[str, Sequence[Bar]] = field(default_factory=dict)
    rates: Mapping[str, Sequence[FxBar]] = field(default_factory=dict)
    # Closes that are not adjusted for dividends, with the dividends and the splits.
    totals: Mapping[str, PriceHistory] = field(default_factory=dict)
    holdings: Sequence[HeldData] = ()
    trades: Sequence[Transaction] = ()
    trade_problem: str = ""


@dataclass(frozen=True)
class Finding:
    rule: Rule
    subject: str
    day: str
    detail: str

    @property
    def key(self) -> str:
        """The same finding has the same key next time. Another value is a new finding."""

        return "|".join((self.rule.id, self.subject, self.day, self.detail))


@dataclass(frozen=True)
class Report:
    findings: tuple[Finding, ...]
    counts: dict[str, int]  # Rows looked at, by what they are.


Row = Mapping[str, Any]
Test = Callable[[pd.DataFrame], "pd.Series[bool]"]
Say = Callable[[Row], str]


def run_checks(data: CheckedData) -> Report:
    """Run every rule. The worst findings come first, then the newest."""

    found: list[Finding] = []
    if data.trade_problem:
        found.append(Finding(_BY_ID["trade-file"], "transactions", "", data.trade_problem))
    found += _check_series(_series(data.prices.items(), _bar), "price")
    found += _check_series(_series(data.rates.items(), _rate), "rate")
    found += _check_holdings(data)
    found += _check_dividends(data)
    found += _check_trades(data)
    found.sort(key=lambda item: (item.subject, item.rule.id))
    found.sort(key=lambda item: item.day, reverse=True)
    found.sort(key=lambda item: item.rule.severity != ERROR)
    return Report(
        findings=tuple(dict.fromkeys(found)),
        counts={
            "closes": sum(len(item) for item in data.prices.values()),
            "currency rates": sum(len(item) for item in data.rates.values()),
            "dividends": sum(len(item.dividends) for item in data.totals.values()),
            "holdings": len(data.holdings),
            "trades": len(data.trades),
        },
    )


def _failures(
    frame: pd.DataFrame, tests: Mapping[str, tuple[Test, Say]], subject: str = "subject"
) -> list[Finding]:
    """Validate a table and turn each failed row into a finding."""

    if frame.empty:
        return []
    schema = pa.DataFrameSchema(
        checks=[pa.Check(test, name=name) for name, (test, _say) in tests.items()]
    )
    try:
        schema.validate(frame, lazy=True)
    except pa.errors.SchemaErrors as exc:
        cases = exc.failure_cases[["check", "index"]].drop_duplicates()
        found = []
        for name, index in cases.itertuples(index=False):
            if name not in tests:
                raise RuntimeError(f"The check {name} could not be run.") from exc
            row = frame.loc[index].to_dict()
            day = row.get("day")
            text = "" if day is None or pd.isna(day) else pd.Timestamp(day).date().isoformat()
            found.append(Finding(_BY_ID[name], str(row[subject]), text, tests[name][1](row)))
        return found
    return []


def _bar(item: Any) -> tuple[date, float]:
    return item.date, item.close


def _rate(item: Any) -> tuple[date, float]:
    return item.date, item.eur_per_unit


def _series(
    named: Iterable[tuple[str, Sequence[Any]]], read: Callable[[Any], tuple[date, float]]
) -> pd.DataFrame:
    """One row for each value, with the value before it."""

    rows = [(name, *read(item)) for name, items in named for item in items]
    frame = pd.DataFrame(rows, columns=["subject", "day", "value"])
    frame["day"] = pd.to_datetime(frame["day"])
    frame["value"] = frame["value"].astype(float)
    frame = frame.sort_values(["subject", "day"], kind="stable").reset_index(drop=True)
    before = frame.groupby("subject").shift(1)
    frame["gap"] = (frame["day"] - before["day"]).dt.days
    both = (frame["value"] > 0) & (before["value"] > 0)
    frame["change"] = (frame["value"] / before["value"] - 1).where(both)
    return frame


def _check_series(frame: pd.DataFrame, kind: str) -> list[Finding]:
    limit = PRICE_JUMP if kind == "price" else RATE_JUMP
    word = "close" if kind == "price" else "rate"
    tests: dict[str, tuple[Test, Say]] = {
        f"{kind}-positive": (
            lambda table: table["value"].map(math.isfinite) & (table["value"] > 0),
            lambda row: f"The {word} is {row['value']:g}.",
        ),
        f"{kind}-gap": (
            lambda table: table["gap"].isna() | (table["gap"] <= MAX_GAP_DAYS),
            lambda row: f"No {word} for {int(row['gap']) - 1} days before this.",
        ),
        f"{kind}-jump": (
            lambda table: table["change"].isna() | (table["change"].abs() <= limit),
            lambda row: f"The {word} changed {row['change']:+.0%} from the one before.",
        ),
    }
    if kind == "price":
        tests["price-duplicate"] = (
            lambda table: ~table.duplicated(["subject", "day"]),
            lambda row: "There is more than one close for this day.",
        )
    return _failures(frame, tests)


def _check_holdings(data: CheckedData) -> list[Finding]:
    rows = []
    for item in data.holdings:
        bars, rates = data.prices.get(item.ticker), data.rates.get(item.currency)
        rows.append(
            {
                "subject": item.ticker,
                "currency": item.currency,
                "quoted": item.quoted,
                "last": bars[-1].date if bars else None,
                "manual": item.manual_day,
                "rate": rates[-1].date if rates else None,
            }
        )
    frame = pd.DataFrame(
        rows, columns=["subject", "currency", "quoted", "last", "manual", "rate"], dtype=object
    )
    oldest = data.today - timedelta(days=MAX_GAP_DAYS)
    oldest_manual = data.today - timedelta(days=MANUAL_DAYS)
    found = _failures(
        frame,
        {
            "price-missing": (
                lambda table: table["last"].notna() | table["manual"].notna(),
                lambda row: "No close and no manual price is saved.",
            ),
            "price-old": (
                lambda table: table["last"].map(lambda day: day is None or day >= oldest),
                lambda row: f"The latest close is from {row['last']}.",
            ),
            # A manual price is used only when there is no close.
            "manual-old": (
                lambda table: (
                    table["last"].notna()
                    | table["manual"].map(lambda day: day is None or day >= oldest_manual)
                ),
                lambda row: f"The manual price is from {row['manual']}.",
            ),
            "currency-differs": (
                lambda table: (
                    table["last"].isna()
                    | (table["quoted"] == "")
                    | (table["quoted"] == table["currency"])
                ),
                lambda row: (
                    f"The price is in {row['quoted']}, but the holding says {row['currency']}."
                ),
            ),
        },
    )
    foreign = frame[(frame["currency"] != "EUR") & frame["last"].notna()]
    return found + _failures(
        foreign.drop_duplicates("currency"),
        {
            "rate-missing": (
                lambda table: table["rate"].notna(),
                lambda row: "No euro rate is saved.",
            ),
            "rate-old": (
                lambda table: table["rate"].map(lambda day: day is None or day >= oldest),
                lambda row: f"The latest rate is from {row['rate']}.",
            ),
        },
        subject="currency",
    )


def _check_dividends(data: CheckedData) -> list[Finding]:
    rows = [
        (ticker, day, amount, _on(history.closes, day))
        for ticker, history in data.totals.items()
        for day, amount in history.dividends
    ]
    frame = pd.DataFrame(rows, columns=["subject", "day", "amount", "close"])
    frame[["amount", "close"]] = frame[["amount", "close"]].astype(float)
    return _failures(
        frame,
        {
            "dividend-positive": (
                lambda table: table["amount"] > 0,
                lambda row: f"The dividend is {row['amount']:g}.",
            ),
            "dividend-duplicate": (
                lambda table: ~table.duplicated(["subject", "day"]),
                lambda row: "There is more than one dividend for this day.",
            ),
            "dividend-large": (
                lambda table: (
                    table["close"].isna() | (table["amount"] <= table["close"] * LARGE_DIVIDEND)
                ),
                lambda row: (
                    f"The dividend {row['amount']:g} is {row['amount'] / row['close']:.0%} "
                    "of the close."
                ),
            ),
        },
    )


def _check_trades(data: CheckedData) -> list[Finding]:
    currency = {item.ticker: item.quoted or item.currency for item in data.holdings}
    rows = []
    for item in data.trades:
        ticker = item.ticker.strip().upper()
        rate = float(item.fx_rate_to_eur)
        known = _rate_on(data, item.currency, item.trade_date)
        rows.append(
            {
                "subject": ticker,
                "day": item.trade_date,
                "same": (
                    item.trade_date,
                    item.account,
                    ticker,
                    item.action,
                    item.quantity,
                    item.unit_price,
                    item.gross_amount,
                    item.currency,
                    item.fee,
                ),
                "action": item.action,
                "currency": item.currency,
                "rate": rate,
                "known_rate": known,
                "price_ratio": _price_ratio(data, item, currency.get(ticker, "")),
            }
        )
    columns = ["subject", "day", "same", "action", "currency", "rate", "known_rate", "price_ratio"]
    frame = pd.DataFrame(rows, columns=columns)
    for name in ("rate", "known_rate", "price_ratio"):
        frame[name] = frame[name].astype(float)
    off = (frame["rate"] / frame["known_rate"] - 1).abs()
    price_off = (frame["price_ratio"] - 1).abs()
    return _failures(
        frame,
        {
            "trade-future": (
                lambda table: table["day"].map(lambda day: day <= data.today),
                lambda row: f"A {_action(row)} has this date.",
            ),
            "trade-duplicate": (
                lambda table: ~table.duplicated("same"),
                lambda row: f"Another {_action(row)} has the same day, quantity, and price.",
            ),
            "trade-euro-rate": (
                lambda table: (table["currency"] != "EUR") | (table["rate"] == 1),
                lambda row: f"A {_action(row)} in euros has the rate {row['rate']:g}.",
            ),
            "trade-rate": (
                lambda table: off.isna() | (off <= TRADE_RATE_OFF),
                lambda row: (
                    f"The rate of a {_action(row)} is {row['rate']:g}, and the saved rate of "
                    f"{row['currency']} is {row['known_rate']:.4g}."
                    + (
                        " It looks like the rate is the wrong way round."
                        if abs(row["rate"] * row["known_rate"] - 1) <= TRADE_RATE_OFF
                        else ""
                    )
                ),
            ),
            "trade-price": (
                lambda table: price_off.isna() | (price_off <= TRADE_PRICE_OFF),
                lambda row: (
                    f"The price of a {_action(row)} is {row['price_ratio']:.2f} times "
                    "the close of the day."
                ),
            ),
        },
    )


def _action(row: Row) -> str:
    return str(row["action"]).replace("osa_", "")


def _price_ratio(data: CheckedData, trade: Transaction, quoted: str) -> float | None:
    """The euro price of a trade as a multiple of that day's close, or None."""

    history = data.totals.get(trade.ticker.strip().upper())
    if trade.action not in {"buy", "sell"} or not trade.unit_price or history is None:
        return None
    close = _on(history.closes, trade.trade_date)
    rate = 1.0 if quoted == "EUR" else _rate_on(data, quoted, trade.trade_date)
    if not close or not rate:
        return None
    # The closes are counted in today's units, so a price before a split is too.
    ratio = math.prod(ratio for day, ratio in history.splits if day > trade.trade_date and ratio)
    return float(trade.unit_price * trade.fx_rate_to_eur) / ratio / (close * rate)


def _rate_on(data: CheckedData, currency: str, day: date) -> float | None:
    if currency == "EUR":
        return None
    return _latest(((item.date, item.eur_per_unit) for item in data.rates.get(currency, ())), day)


def _on(closes: Sequence[Bar], day: date) -> float | None:
    return _latest(((item.date, item.close) for item in closes), day)


def _latest(points: Iterable[tuple[date, float]], day: date) -> float | None:
    """The value of the day, or of the last day within a week before it."""

    best: tuple[date, float] | None = None
    for when, value in points:
        if day - timedelta(days=MAX_GAP_DAYS) <= when <= day and (best is None or when >= best[0]):
            best = (when, value)
    return best[1] if best else None
