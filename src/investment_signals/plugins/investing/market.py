"""Market data ports.

``FixtureMarket`` reads the committed example files and is the default, so the
brief and the tests run offline. ``YFinanceMarket`` is the first live adapter.
ECB policy-rate retrieval is optional and never blocks the brief.
"""

import csv
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx
import yaml

from investment_signals.plugins.investing.company_dates import (
    CompanyDates,
    dates_from_info,
    load_fixture_dates,
)
from investment_signals.plugins.investing.dividends import (
    DividendQuote,
    dividend_rate_from_info,
    plausible_dividend,
)
from investment_signals.plugins.investing.fees import (
    Charge,
    expense_ratio_from_info,
    plausible_ratio,
)
from investment_signals.plugins.investing.indicators import StatementFacts
from investment_signals.plugins.investing.lookthrough import Allocation, allocation_from_maps
from investment_signals.plugins.investing.models import Bar, Fundamentals, FxBar, PolicyRate
from investment_signals.plugins.investing.profile import Profile, load_fixture_profiles
from investment_signals.plugins.investing.total_return import PriceHistory

# Deposit facility rate, last observation, SDMX CSV.
# https://data.ecb.europa.eu/data/data-categories
ECB_DEPOSIT_FACILITY_URL = (
    "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV"
    "?lastNObservations=1&format=csvdata"
)


class MarketDataError(RuntimeError):
    """A market-data request could not be satisfied."""


# yfinance logs every 404, delisting guess, and expired Yahoo cookie at ERROR.
# A missing price already reaches the user as a missing_data warning.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

# One yfinance adapter per end date, shared for this long. The dashboard
# builds a market for each panel on each request; without this, every page
# load fetched every ticker several times and Yahoo began refusing requests.
LIVE_MARKET_TTL_SECONDS = 15 * 60
_live_markets: dict[date, tuple[float, "YFinanceMarket"]] = {}


def clear_live_markets() -> None:
    """Forget cached yfinance adapters, for tests and for a forced refresh."""

    _live_markets.clear()


@runtime_checkable
class TotalHistoryMarket(Protocol):
    """A market that can also give closes and dividends separately."""

    def total_history(self, ticker: str) -> PriceHistory:
        """Closes without dividend adjustment, and the dividends and splits."""


class MarketData(Protocol):
    """Prices, fundamentals, FX, and one policy rate."""

    source: str

    def history(self, ticker: str) -> list[Bar]:
        """Daily closes in the listing currency."""

    def fundamentals(self, ticker: str) -> Fundamentals:
        """Point-in-time fundamentals. Missing fields are None."""

    def expense_ratio(self, ticker: str) -> Charge:
        """Ongoing charge as a fraction. A missing charge has ratio None."""

    def dividend_rate(self, ticker: str) -> DividendQuote:
        """Annual dividend per share. A missing amount has per_share None."""

    def fx(self, currency: str) -> list[FxBar]:
        """Euros per one unit of ``currency``. EUR does not need a series."""

    def policy_rate(self) -> PolicyRate:
        """A reference rate, or an unavailable rate when the source fails."""


class FixtureMarket:
    """Read ``prices.csv``, ``fx.csv``, ``fundamentals.yaml``, and ``policy_rate.yaml``."""

    source = "fixture"

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._prices = _read_prices(directory / "prices.csv")
        self._fx = _read_fx(directory / "fx.csv") if (directory / "fx.csv").exists() else {}
        self._payments = _read_payments(directory / "dividends.csv")
        fundamentals_path = directory / "fundamentals.yaml"
        self._fundamentals = (
            _read_fundamentals(fundamentals_path) if fundamentals_path.exists() else {}
        )
        self._charges = _read_charges(fundamentals_path) if fundamentals_path.exists() else {}
        self._dividends = _read_dividends(fundamentals_path) if fundamentals_path.exists() else {}
        self._allocations = (
            _read_allocations(fundamentals_path) if fundamentals_path.exists() else {}
        )
        self._statements = _read_statements(fundamentals_path) if fundamentals_path.exists() else {}
        policy_path = directory / "policy_rate.yaml"
        self._policy = (
            _read_policy(policy_path) if policy_path.exists() else _unavailable("fixture")
        )

    def history(self, ticker: str) -> list[Bar]:
        bars = self._prices.get(ticker.upper())
        if not bars:
            raise MarketDataError(f"fixture has no prices for {ticker}")
        return list(bars)

    def total_history(self, ticker: str) -> PriceHistory:
        paid = self._payments.get(ticker.upper(), ())
        return PriceHistory(tuple(self.history(ticker)), tuple(paid))

    def fundamentals(self, ticker: str) -> Fundamentals:
        found = self._fundamentals.get(ticker.upper())
        if found is not None:
            return found
        return Fundamentals(
            ticker=ticker.upper(),
            name=ticker.upper(),
            sector="Unknown",
            trailing_pe=None,
            dividend_yield=None,
            market_cap=None,
            currency="EUR",
        )

    def expense_ratio(self, ticker: str) -> Charge:
        found = self._charges.get(ticker.upper())
        if found is not None:
            return found
        return Charge(None, "Demo data (fictional)", None)

    def dividend_rate(self, ticker: str) -> DividendQuote:
        found = self._dividends.get(ticker.upper())
        if found is not None:
            return found
        return DividendQuote(None, "Demo data (fictional)", None)

    def allocation(self, ticker: str) -> Allocation | None:
        return self._allocations.get(ticker.upper())

    def country(self, ticker: str) -> str:
        return self.fundamentals(ticker).country

    def profile(self, ticker: str) -> Profile | None:
        return load_fixture_profiles(self.directory / "fundamentals.yaml").get(ticker.upper())

    def company_dates(self, ticker: str) -> CompanyDates | None:
        return load_fixture_dates(self.directory / "fundamentals.yaml").get(ticker.upper())

    def fx(self, currency: str) -> list[FxBar]:
        code = currency.upper()
        if code == "EUR":
            return []
        bars = self._fx.get(code)
        if not bars:
            raise MarketDataError(f"fixture has no euro FX series for {code}")
        return list(bars)

    def policy_rate(self) -> PolicyRate:
        return self._policy

    def statement(self, ticker: str, *, retrieved: date) -> StatementFacts:
        """Reported ratios from the fixture. ``retrieved`` is unused; the file has its own date."""

        del retrieved
        found = self._statements.get(ticker.upper())
        if found is not None:
            return found
        return StatementFacts(
            trailing_pe=None,
            ev_to_ebitda=None,
            profit_margin=None,
            revenue_growth=None,
            debt_to_equity=None,
            source="Demo data (fictional)",
            as_of=None,
        )


class YFinanceMarket:
    """Live prices and fundamentals through yfinance, plus an optional ECB rate."""

    source = "yfinance"

    def __init__(self, start: date, end: date) -> None:
        if start >= end:
            raise MarketDataError("the yfinance window is empty")
        self.start = start
        self.end = end
        self._history: dict[str, list[Bar]] = {}
        self._failed: dict[str, str] = {}
        self._fx: dict[str, list[FxBar]] = {}
        self._fundamentals: dict[str, Fundamentals] = {}
        self._charges: dict[str, Charge] = {}
        self._dividends: dict[str, DividendQuote] = {}
        self._allocations: dict[str, Allocation | None] = {}
        self._info: dict[str, dict[str, Any] | None] = {}
        self._policy: PolicyRate | None = None

    def history(self, ticker: str) -> list[Bar]:
        key = ticker.upper()
        if key in self._failed:
            raise MarketDataError(self._failed[key])
        if key not in self._history:
            try:
                frame = _download(ticker, self.start, self.end)
                bars = [Bar(day, close) for day, close in closes_from_frame(frame)]
                if not bars:
                    raise MarketDataError(f"yfinance returned no closes for {ticker}")
            except MarketDataError as exc:
                # Remember the failure, so a ticker Yahoo does not know is asked once.
                self._failed[key] = str(exc)
                raise
            self._history[key] = bars
        return list(self._history[key])

    def fundamentals(self, ticker: str) -> Fundamentals:
        key = ticker.upper()
        if key not in self._fundamentals:
            info = self._load_info(ticker)
            if info is None:
                self._fundamentals[key] = Fundamentals(
                    ticker=key,
                    name=key,
                    sector="",
                    trailing_pe=None,
                    dividend_yield=None,
                    market_cap=None,
                    currency="",
                )
            else:
                self._fundamentals[key] = fundamentals_from_info(key, info)
        return self._fundamentals[key]

    def expense_ratio(self, ticker: str) -> Charge:
        key = ticker.upper()
        if key not in self._charges:
            info = self._load_info(ticker)
            ratio = expense_ratio_from_info(info) if info is not None else None
            if ratio is None and _fund_quote(info):
                ratio = fund_expense_ratio(ticker)
            self._charges[key] = Charge(ratio, self.source, self.end if ratio is not None else None)
        return self._charges[key]

    def dividend_rate(self, ticker: str) -> DividendQuote:
        key = ticker.upper()
        if key not in self._dividends:
            info = self._load_info(ticker)
            amount = dividend_rate_from_info(info) if info is not None else None
            self._dividends[key] = DividendQuote(
                amount, self.source, self.end if amount is not None else None
            )
        return self._dividends[key]

    def allocation(self, ticker: str) -> Allocation | None:
        key = ticker.upper()
        if key not in self._allocations:
            info = self._load_info(ticker)
            found = allocation_from_info(info) if info is not None else None
            if found is None and _fund_quote(info):
                found = fund_allocation(ticker, as_of=self.end)
            self._allocations[key] = found
        return self._allocations[key]

    def country(self, ticker: str) -> str:
        return self.fundamentals(ticker).country

    def statement(self, ticker: str, *, retrieved: date) -> StatementFacts:
        """Reported ratios from yfinance. Missing keys stay blank.

        ``retrieved`` is the day the adapter was read, not a fiscal period.
        """

        info = self._load_info(ticker)
        if info is None:
            return StatementFacts(
                trailing_pe=None,
                ev_to_ebitda=None,
                profit_margin=None,
                revenue_growth=None,
                debt_to_equity=None,
                source=self.source,
                as_of=retrieved,
            )
        return statement_from_info(info, source=self.source, as_of=retrieved)

    def company_dates(self, ticker: str) -> CompanyDates | None:
        if looks_like_isin(ticker):
            return None
        info = self._load_info(ticker)
        return None if info is None else dates_from_info(info, as_of=self.end)

    def _load_info(self, ticker: str) -> dict[str, Any] | None:
        key = ticker.upper()
        if key not in self._info:
            try:
                self._info[key] = _ticker_info(ticker)
            except (MarketDataError, OSError, ValueError, TypeError, KeyError, RuntimeError):
                self._info[key] = None
        return self._info[key]

    def fx(self, currency: str) -> list[FxBar]:
        code = currency.upper()
        if code == "EUR":
            return []
        if code not in self._fx:
            # EURXXX=X is units of the foreign currency per one euro.
            pair = f"EUR{code}=X"
            frame = _download(pair, self.start, self.end)
            closes = closes_from_frame(frame)
            self._fx[code] = eur_per_unit_from_euro_pair(closes)
            if not self._fx[code]:
                raise MarketDataError(f"yfinance returned no FX closes for {pair}")
        return list(self._fx[code])

    def policy_rate(self) -> PolicyRate:
        if self._policy is None:
            try:
                self._policy = fetch_ecb_deposit_rate()
            except (MarketDataError, httpx.HTTPError, OSError):
                self._policy = _unavailable("ecb")
        return self._policy


def build_market(kind: str, market_dir: Path, today: date | None = None) -> MarketData:
    """Construct the fixture or yfinance adapter."""

    if kind == "fixture":
        if not market_dir.exists():
            raise MarketDataError(f"market fixture directory does not exist: {market_dir}")
        return FixtureMarket(market_dir)
    if kind == "yfinance":
        end = today or date.today()
        now = time.monotonic()
        cached = _live_markets.get(end)
        if cached is not None and now - cached[0] < LIVE_MARKET_TTL_SECONDS:
            return cached[1]
        market = YFinanceMarket(end - timedelta(days=200), end)
        _live_markets[end] = (now, market)
        return market
    raise MarketDataError("market must be fixture or yfinance")


def closes_from_frame(frame: Any) -> list[tuple[date, float]]:
    """Pull a close series out of a yfinance download frame.

    Recent yfinance builds use a flat ``Close`` column or a MultiIndex whose
    first level is ``Close``. NaN rows are skipped.
    """

    if not list(getattr(frame, "columns", [])):
        raise MarketDataError("price frame has no columns")
    rows = _positive_rows(frame, "close")
    if rows is None:
        raise MarketDataError("price frame has no close column")
    return rows


@dataclass(frozen=True)
class DownloadedHistory:
    """One download: closes adjusted for dividends, and the parts they are made of."""

    adjusted: list[tuple[date, float]]
    history: PriceHistory


def history_from_frame(frame: Any) -> DownloadedHistory:
    """Read a yfinance frame downloaded with ``auto_adjust=False`` and ``actions=True``."""

    closes = closes_from_frame(frame)
    adjusted = _positive_rows(frame, "adj close")
    dividends = _positive_rows(frame, "dividends")
    if adjusted is None or dividends is None:
        raise MarketDataError("price frame has no dividend columns")
    # A fund can also pay out realized gains. Yahoo lists those apart from dividends.
    paid = dividends + (_positive_rows(frame, "capital gains") or [])
    return DownloadedHistory(
        adjusted=adjusted,
        history=PriceHistory(
            closes=tuple(Bar(day, close) for day, close in closes),
            dividends=tuple(sorted(paid)),
            splits=tuple(_positive_rows(frame, "stock splits") or ()),
        ),
    )


def _positive_rows(frame: Any, name: str) -> list[tuple[date, float]] | None:
    """The rows of one column that hold a positive number, or None without the column."""

    for column in frame.columns:
        label = column[0] if isinstance(column, tuple) else column
        if str(label).lower() != name:
            continue
        rows: list[tuple[date, float]] = []
        for index, value in frame[column].items():
            number = _float_or_none(value)
            if number is not None and number > 0:
                rows.append((_as_date(index), number))
        rows.sort(key=lambda item: item[0])
        return rows
    return None


def eur_per_unit_from_euro_pair(closes: list[tuple[date, float]]) -> list[FxBar]:
    """Invert a 'foreign units per euro' series into euros per foreign unit."""

    bars: list[FxBar] = []
    for day, foreign_per_euro in closes:
        if foreign_per_euro <= 0:
            continue
        bars.append(FxBar(day, 1.0 / foreign_per_euro))
    return bars


def statement_from_info(info: dict[str, Any], *, source: str, as_of: date | None) -> StatementFacts:
    """Map yfinance ``info`` keys. Missing keys stay None.

    ``debtToEquity`` is the ratio times 100 on Yahoo, so a raw value above 5
    is divided by 100. A fixture file stores the ratio itself and does not
    use this function. Profit margin and revenue growth are fractions.
    """

    raw_debt = info.get("debtToEquity")
    if raw_debt is None and "debt_to_equity" in info:
        debt = _optional_float(info.get("debt_to_equity"))
    else:
        debt = _yahoo_debt_to_equity(raw_debt)
    return StatementFacts(
        trailing_pe=_optional_float(info.get("trailingPE", info.get("trailing_pe"))),
        ev_to_ebitda=_optional_float(info.get("enterpriseToEbitda", info.get("ev_to_ebitda"))),
        profit_margin=_optional_float(info.get("profitMargins", info.get("profit_margin"))),
        revenue_growth=_optional_float(info.get("revenueGrowth", info.get("revenue_growth"))),
        debt_to_equity=debt,
        source=source,
        as_of=as_of,
    )


def _yahoo_debt_to_equity(value: object) -> float | None:
    """Yahoo's debtToEquity is a percent. 47.5 becomes 0.475. A ratio at or below 5 is kept."""

    number = _optional_float(value)
    if number is None:
        return None
    if number > 5:
        return number / 100.0
    return number


def fundamentals_from_info(ticker: str, info: dict[str, Any]) -> Fundamentals:
    """Map a yfinance ``info`` dict. Yahoo gives the dividend yield in percent: 0.4 is 0.4%."""

    percent = _optional_float(info.get("dividendYield"))
    dividend = None if percent is None else percent / 100.0
    # Yahoo sometimes answers without a currency. A guess would look like a wrong holding.
    currency = str(info.get("currency") or "").upper()
    name = str(info.get("shortName") or info.get("longName") or ticker)
    sector = str(info.get("sector") or "Unknown")
    return Fundamentals(
        ticker=ticker,
        name=name,
        sector=sector,
        trailing_pe=_optional_float(info.get("trailingPE")),
        dividend_yield=dividend,
        market_cap=_optional_float(info.get("marketCap")),
        currency=currency,
        country=str(info.get("country") or ""),
    )


def parse_ecb_csv(text: str) -> PolicyRate:
    """Parse an ECB SDMX CSV. Observations are quoted in percent, not as a fraction."""

    reader = csv.DictReader(text.splitlines())
    last: dict[str, str] | None = None
    for row in reader:
        value = (row.get("OBS_VALUE") or "").strip()
        if value:
            last = row
    if last is None:
        raise MarketDataError("ECB response did not contain an observation")
    percent = float(last["OBS_VALUE"])
    raw_period = last.get("TIME_PERIOD") or ""
    as_of = date.fromisoformat(raw_period[:10])
    return PolicyRate(
        name="ECB deposit facility rate",
        rate=percent / 100.0,
        as_of=as_of,
        source="ecb",
    )


def fetch_ecb_deposit_rate(client: httpx.Client | None = None) -> PolicyRate:
    """Download the latest ECB deposit facility rate."""

    if client is None:
        with httpx.Client(timeout=10.0) as owned:
            response = owned.get(ECB_DEPOSIT_FACILITY_URL)
            response.raise_for_status()
            return parse_ecb_csv(response.text)
    response = client.get(ECB_DEPOSIT_FACILITY_URL)
    response.raise_for_status()
    return parse_ecb_csv(response.text)


def closing_price(ticker: str, day: date) -> Decimal | None:
    """The unadjusted close on ``day`` or the last trading day before it."""

    frame = _download(ticker, day - timedelta(days=7), day, adjusted=False)
    closes = closes_from_frame(frame)
    usable = [close for when, close in closes if when <= day]
    return Decimal(str(round(usable[-1], 6))) if usable else None


_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def looks_like_isin(ticker: str) -> bool:
    """True for an ISIN such as ``IE00B53SZB19``, which is not an exchange ticker."""

    return _ISIN.fullmatch(ticker.strip().upper()) is not None


def _refuse_isin(ticker: str) -> None:
    # yfinance treats an ISIN as a search: it can resolve to another security,
    # or to an empty ticker that it then downloads. Neither is a price.
    if looks_like_isin(ticker):
        raise MarketDataError(
            f"{ticker} is an ISIN, not an exchange ticker. Give the holding a Yahoo "
            "ticker, or a manual euro price."
        )


def _download(
    ticker: str, start: date, end: date, *, adjusted: bool = True, actions: bool = False
) -> Any:
    _refuse_isin(ticker)
    try:
        import yfinance as yf
    except ImportError as exc:
        raise MarketDataError("yfinance is not installed") from exc
    # yfinance treats ``end`` as exclusive.
    frame = yf.download(
        ticker,
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        progress=False,
        auto_adjust=adjusted,
        actions=actions,
    )
    return frame


def _ticker_info(ticker: str) -> dict[str, Any]:
    _refuse_isin(ticker)
    try:
        import yfinance as yf
    except ImportError as exc:
        raise MarketDataError("yfinance is not installed") from exc
    ticker_obj = yf.Ticker(ticker)
    info = ticker_obj.info
    info = {} if not isinstance(info, dict) else dict(info)
    if expense_ratio_from_info(info) is None and _fund_quote(info):
        ratio = fund_expense_ratio(ticker)
        if ratio is not None:
            info["annualReportExpenseRatio"] = ratio
    if _fund_quote(info) and allocation_from_info(info) is None:
        found = fund_allocation(ticker, as_of=None)
        if found is not None and found.sectors:
            info["sector_weights"] = dict(found.sectors)
    return info


def _read_prices(path: Path) -> dict[str, list[Bar]]:
    if not path.exists():
        raise MarketDataError(f"missing {path}")
    grouped: dict[str, list[Bar]] = {}
    for row in _csv_rows(path):
        ticker = row["ticker"].strip().upper()
        grouped.setdefault(ticker, []).append(
            Bar(date.fromisoformat(row["date"]), float(row["close"]))
        )
    for bars in grouped.values():
        bars.sort(key=lambda bar: bar.date)
    return grouped


def _read_payments(path: Path) -> dict[str, list[tuple[date, float]]]:
    """Dividends per unit by ex-dividend day. A missing file is no dividends."""

    grouped: dict[str, list[tuple[date, float]]] = {}
    if not path.exists():
        return grouped
    for row in _csv_rows(path):
        ticker = row["ticker"].strip().upper()
        grouped.setdefault(ticker, []).append(
            (date.fromisoformat(row["date"]), float(row["amount"]))
        )
    for rows in grouped.values():
        rows.sort()
    return grouped


def _read_fx(path: Path) -> dict[str, list[FxBar]]:
    grouped: dict[str, list[FxBar]] = {}
    for row in _csv_rows(path):
        currency = row["currency"].strip().upper()
        grouped.setdefault(currency, []).append(
            FxBar(date.fromisoformat(row["date"]), float(row["eur_per_unit"]))
        )
    for bars in grouped.values():
        bars.sort(key=lambda bar: bar.date)
    return grouped


def _read_statements(path: Path) -> dict[str, StatementFacts]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise MarketDataError(f"{path} must be a mapping of tickers")
    parsed: dict[str, StatementFacts] = {}
    for ticker, body in raw.items():
        if not isinstance(body, dict):
            raise MarketDataError(f"fundamentals for {ticker} must be a mapping")
        key = str(ticker).upper()
        as_of_raw = body.get("as_of")
        as_of = None
        if as_of_raw:
            try:
                as_of = date.fromisoformat(str(as_of_raw))
            except ValueError as exc:
                raise MarketDataError(f"fundamentals as_of for {ticker} is not a date") from exc
        parsed[key] = StatementFacts(
            trailing_pe=_optional_float(body.get("trailing_pe")),
            ev_to_ebitda=_optional_float(body.get("ev_to_ebitda")),
            profit_margin=_optional_float(body.get("profit_margin")),
            revenue_growth=_optional_float(body.get("revenue_growth")),
            debt_to_equity=_optional_float(body.get("debt_to_equity")),
            source="Demo data (fictional)",
            as_of=as_of,
        )
    return parsed


def _read_charges(path: Path) -> dict[str, Charge]:
    """Optional ``ongoing_charge`` on a fixture row. The value is a fraction."""

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    parsed: dict[str, Charge] = {}
    for ticker, body in raw.items():
        if not isinstance(body, dict) or "ongoing_charge" not in body:
            continue
        ratio = plausible_ratio(body.get("ongoing_charge"))
        if ratio is None:
            continue
        as_of_raw = body.get("as_of")
        as_of = date.fromisoformat(str(as_of_raw)) if as_of_raw else None
        parsed[str(ticker).upper()] = Charge(ratio, "Demo data (fictional)", as_of)
    return parsed


def _read_dividends(path: Path) -> dict[str, DividendQuote]:
    """Optional ``dividend_rate`` on a fixture row. The value is per share."""

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    parsed: dict[str, DividendQuote] = {}
    for ticker, body in raw.items():
        if not isinstance(body, dict) or "dividend_rate" not in body:
            continue
        amount = plausible_dividend(body.get("dividend_rate"))
        if amount is None:
            continue
        as_of_raw = body.get("as_of")
        as_of = date.fromisoformat(str(as_of_raw)) if as_of_raw else None
        parsed[str(ticker).upper()] = DividendQuote(amount, "Demo data (fictional)", as_of)
    return parsed


def _fund_quote(info: dict[str, Any] | None) -> bool:
    if info is None:
        return False
    kind = str(info.get("quoteType") or "").upper()
    return kind in {"ETF", "MUTUALFUND"}


def fund_expense_ratio(ticker: str) -> float | None:
    """Yahoo's annual report expense ratio for a fund or ETF, or None.

    ``Ticker.info`` in the installed yfinance does not carry this figure.
    ``funds_data.fund_operations`` does, as a fraction. An ISIN is refused
    before the request. A failed read stays blank.
    """

    _refuse_isin(ticker)
    try:
        import yfinance as yf
    except ImportError:
        return None
    try:
        frame = yf.Ticker(ticker).funds_data.fund_operations
        row = frame.loc["Annual Report Expense Ratio"]
    except (
        MarketDataError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        AttributeError,
    ):
        return None
    items = row.items() if hasattr(row, "items") else ()
    for column, value in items:
        if str(column) == "Category Average":
            continue
        ratio = plausible_ratio(value)
        if ratio is not None:
            return ratio
    return None


def _read_fundamentals(path: Path) -> dict[str, Fundamentals]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise MarketDataError(f"{path} must be a mapping of tickers")
    parsed: dict[str, Fundamentals] = {}
    for ticker, body in raw.items():
        if not isinstance(body, dict):
            raise MarketDataError(f"fundamentals for {ticker} must be a mapping")
        key = str(ticker).upper()
        parsed[key] = Fundamentals(
            ticker=key,
            name=str(body.get("name") or key),
            sector=str(body.get("sector") or "Unknown"),
            trailing_pe=_optional_float(body.get("trailing_pe")),
            dividend_yield=_optional_float(body.get("dividend_yield")),
            market_cap=_optional_float(body.get("market_cap")),
            currency=str(body.get("currency") or "EUR").upper(),
            country=str(body.get("country") or ""),
        )
    return parsed


def _read_allocations(path: Path) -> dict[str, Allocation]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    parsed: dict[str, Allocation] = {}
    for ticker, body in raw.items():
        if not isinstance(body, dict):
            continue
        as_of_raw = body.get("as_of")
        as_of = date.fromisoformat(str(as_of_raw)) if as_of_raw else None
        found = allocation_from_maps(
            body.get("sector_weights"),
            body.get("country_weights"),
            source="Demo data (fictional)",
            as_of=as_of,
        )
        if found is not None:
            parsed[str(ticker).upper()] = found
    return parsed


def allocation_from_info(info: dict[str, Any]) -> Allocation | None:
    """A split already attached to an info dict by the refresh."""

    return allocation_from_maps(
        info.get("sector_weights"),
        info.get("country_weights"),
        source="yfinance",
        as_of=None,
    )


def fund_allocation(ticker: str, *, as_of: date | None) -> Allocation | None:
    """Yahoo sector weights for a fund or ETF. Country weights are not in this source."""

    _refuse_isin(ticker)
    try:
        import yfinance as yf
    except ImportError:
        return None
    try:
        weights = yf.Ticker(ticker).funds_data.sector_weightings
    except (
        MarketDataError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        AttributeError,
    ):
        return None
    if not isinstance(weights, dict):
        return None
    return allocation_from_maps(weights, None, source="yfinance", as_of=as_of)


def _read_policy(path: Path) -> PolicyRate:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise MarketDataError(f"{path} must be a mapping")
    as_of_raw = raw.get("as_of")
    as_of = date.fromisoformat(str(as_of_raw)) if as_of_raw else None
    return PolicyRate(
        name=str(raw.get("name") or "Policy rate"),
        rate=_optional_float(raw.get("rate")),
        as_of=as_of,
        source=str(raw.get("source") or "fixture"),
    )


def _csv_rows(path: Path) -> list[dict[str, str]]:
    reader = csv.DictReader(path.read_text(encoding="utf-8").splitlines())
    if reader.fieldnames is None:
        raise MarketDataError(f"{path} has no header")
    rows: list[dict[str, str]] = []
    for row in reader:
        if row is None:
            continue
        cleaned = {key: (value or "").strip() for key, value in row.items() if key}
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


def _unavailable(source: str) -> PolicyRate:
    return PolicyRate(name="Policy rate", rate=None, as_of=None, source=source)


def _as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    iso = getattr(value, "date", None)
    if callable(iso):
        converted = iso()
        if isinstance(converted, datetime):
            return converted.date()
        if isinstance(converted, date):
            return converted
    return date.fromisoformat(str(value)[:10])


def _float_or_none(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def _optional_float(value: object) -> float | None:
    return _float_or_none(value)
