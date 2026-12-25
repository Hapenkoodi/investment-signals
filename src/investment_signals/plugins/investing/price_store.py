"""Local price store and a background refresh.

The dashboard reads this SQLite file and does not wait for the network.
A refresh fetches tickers in parallel and writes the file. An old file
still prices the book when the network is down. The file belongs next
to the other private data and is not committed.
"""

from __future__ import annotations

import gc
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from investment_signals.plugins.investing.company_dates import (
    CompanyDates,
    dates_from_info,
    dates_from_row,
    dates_to_row,
)
from investment_signals.plugins.investing.dividends import (
    DividendQuote,
    dividend_rate_from_info,
)
from investment_signals.plugins.investing.feeds import (
    SavedFeed,
    release_from_row,
    release_to_row,
)
from investment_signals.plugins.investing.fees import Charge, expense_ratio_from_info
from investment_signals.plugins.investing.indicators import StatementFacts
from investment_signals.plugins.investing.lookthrough import Allocation, allocation_from_maps
from investment_signals.plugins.investing.market import (
    DownloadedHistory,
    MarketDataError,
    _download,
    _refuse_isin,
    _ticker_info,
    allocation_from_info,
    closes_from_frame,
    fundamentals_from_info,
    history_from_frame,
    looks_like_isin,
    statement_from_info,
)
from investment_signals.plugins.investing.models import Bar, Fundamentals, FxBar, PolicyRate
from investment_signals.plugins.investing.profile import (
    Profile,
    merge_profiles,
    profile_from_info,
    profile_from_row,
)
from investment_signals.plugins.investing.total_return import PriceHistory

BarsFetcher = Callable[[str, date, date], list[tuple[date, float]]]
HistoryFetcher = Callable[[str, date, date], DownloadedHistory]
InfoFetcher = Callable[[str], dict[str, object] | None]

# Two years and a margin, so the dashboard can show every period up to 2Y.
REFRESH_DAYS = 760
_WORKERS = 8
_lock = threading.Lock()
_running = False
_stop = threading.Event()


@dataclass(frozen=True)
class RefreshResult:
    saved: tuple[str, ...]
    skipped: tuple[str, ...]
    failed: tuple[str, ...]


class PriceStore:
    """Daily closes, FX, and fundamentals in one SQLite file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS bars (
                    ticker TEXT NOT NULL,
                    day TEXT NOT NULL,
                    close REAL NOT NULL,
                    raw_close REAL,
                    PRIMARY KEY (ticker, day)
                );
                CREATE TABLE IF NOT EXISTS actions (
                    ticker TEXT NOT NULL,
                    day TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    amount REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS actions_ticker ON actions (ticker);
                CREATE TABLE IF NOT EXISTS fx (
                    currency TEXT NOT NULL,
                    day TEXT NOT NULL,
                    eur_per_unit REAL NOT NULL,
                    PRIMARY KEY (currency, day)
                );
                CREATE TABLE IF NOT EXISTS fundamentals (
                    ticker TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    trailing_pe REAL,
                    dividend_yield REAL,
                    market_cap REAL,
                    currency TEXT NOT NULL,
                    ev_to_ebitda REAL,
                    profit_margin REAL,
                    revenue_growth REAL,
                    debt_to_equity REAL,
                    source TEXT NOT NULL,
                    as_of TEXT,
                    expense_ratio REAL,
                    country TEXT,
                    sector_weights TEXT,
                    country_weights TEXT,
                    dividend_rate REAL,
                    profile TEXT,
                    calendar TEXT
                );
                CREATE TABLE IF NOT EXISTS feeds (
                    ticker TEXT PRIMARY KEY,
                    address TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    releases TEXT NOT NULL,
                    dropped INTEGER NOT NULL,
                    error TEXT NOT NULL
                );
                """
            )
            if "raw_close" not in {row[1] for row in db.execute("PRAGMA table_info(bars)")}:
                db.execute("ALTER TABLE bars ADD COLUMN raw_close REAL")
            columns = {row[1] for row in db.execute("PRAGMA table_info(fundamentals)")}
            if "expense_ratio" not in columns:
                db.execute("ALTER TABLE fundamentals ADD COLUMN expense_ratio REAL")
            for column in ("country", "sector_weights", "country_weights", "profile", "calendar"):
                if column not in columns:
                    db.execute(f"ALTER TABLE fundamentals ADD COLUMN {column} TEXT")
            if "dividend_rate" not in columns:
                db.execute("ALTER TABLE fundamentals ADD COLUMN dividend_rate REAL")

    def replace_bars(self, ticker: str, rows: Sequence[tuple[date, float]]) -> None:
        key = ticker.upper()
        with self._connect() as db:
            db.execute("DELETE FROM bars WHERE ticker = ?", (key,))
            db.executemany(
                "INSERT INTO bars (ticker, day, close) VALUES (?, ?, ?)",
                [(key, day.isoformat(), close) for day, close in rows],
            )

    def bars(self, ticker: str) -> list[Bar]:
        key = ticker.upper()
        with self._connect() as db:
            found = db.execute(
                "SELECT day, close FROM bars WHERE ticker = ? ORDER BY day",
                (key,),
            ).fetchall()
        return [Bar(date.fromisoformat(day), float(close)) for day, close in found]

    def replace_history(self, ticker: str, found: DownloadedHistory) -> None:
        """Save both kinds of close, and the dividends and splits, in one step."""

        key = ticker.upper()
        raw = {bar.date: bar.close for bar in found.history.closes}
        rows = [(key, day.isoformat(), close, raw.get(day)) for day, close in found.adjusted]
        actions = [
            (key, day.isoformat(), kind, amount)
            for kind, items in (
                ("dividend", found.history.dividends),
                ("split", found.history.splits),
            )
            for day, amount in items
        ]
        with self._connect() as db:
            db.execute("DELETE FROM bars WHERE ticker = ?", (key,))
            db.execute("DELETE FROM actions WHERE ticker = ?", (key,))
            db.executemany(
                "INSERT INTO bars (ticker, day, close, raw_close) VALUES (?, ?, ?, ?)", rows
            )
            db.executemany(
                "INSERT INTO actions (ticker, day, kind, amount) VALUES (?, ?, ?, ?)", actions
            )

    def total_history(self, ticker: str) -> PriceHistory | None:
        """Closes without dividend adjustment, or None when they have not been saved."""

        key = ticker.upper()
        with self._connect() as db:
            bars = db.execute(
                "SELECT day, raw_close FROM bars WHERE ticker = ? AND raw_close IS NOT NULL "
                "ORDER BY day",
                (key,),
            ).fetchall()
            actions = db.execute(
                "SELECT day, kind, amount FROM actions WHERE ticker = ? ORDER BY day", (key,)
            ).fetchall()
        if not bars:
            return None
        by_kind: dict[str, list[tuple[date, float]]] = {"dividend": [], "split": []}
        for day, kind, amount in actions:
            by_kind[kind].append((date.fromisoformat(day), float(amount)))
        return PriceHistory(
            closes=tuple(Bar(date.fromisoformat(day), float(close)) for day, close in bars),
            dividends=tuple(by_kind["dividend"]),
            splits=tuple(by_kind["split"]),
        )

    def replace_fx(self, currency: str, rows: Sequence[tuple[date, float]]) -> None:
        code = currency.upper()
        with self._connect() as db:
            db.execute("DELETE FROM fx WHERE currency = ?", (code,))
            db.executemany(
                "INSERT INTO fx (currency, day, eur_per_unit) VALUES (?, ?, ?)",
                [(code, day.isoformat(), value) for day, value in rows],
            )

    def fx(self, currency: str) -> list[FxBar]:
        code = currency.upper()
        with self._connect() as db:
            found = db.execute(
                "SELECT day, eur_per_unit FROM fx WHERE currency = ? ORDER BY day",
                (code,),
            ).fetchall()
        return [FxBar(date.fromisoformat(day), float(value)) for day, value in found]

    def save_facts(
        self,
        facts: Fundamentals,
        statement: StatementFacts,
        expense_ratio: float | None = None,
        allocation: Allocation | None = None,
        dividend_rate: float | None = None,
    ) -> None:
        as_of = statement.as_of.isoformat() if statement.as_of else None
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO fundamentals (
                    ticker, name, sector, trailing_pe, dividend_yield, market_cap,
                    currency, ev_to_ebitda, profit_margin, revenue_growth,
                    debt_to_equity, source, as_of, expense_ratio,
                    country, sector_weights, country_weights, dividend_rate
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    name = excluded.name,
                    sector = excluded.sector,
                    trailing_pe = excluded.trailing_pe,
                    dividend_yield = excluded.dividend_yield,
                    market_cap = excluded.market_cap,
                    currency = excluded.currency,
                    ev_to_ebitda = excluded.ev_to_ebitda,
                    profit_margin = excluded.profit_margin,
                    revenue_growth = excluded.revenue_growth,
                    debt_to_equity = excluded.debt_to_equity,
                    source = excluded.source,
                    as_of = excluded.as_of,
                    expense_ratio = excluded.expense_ratio,
                    country = excluded.country,
                    sector_weights = excluded.sector_weights,
                    country_weights = excluded.country_weights,
                    dividend_rate = excluded.dividend_rate
                """,
                (
                    facts.ticker.upper(),
                    facts.name,
                    facts.sector,
                    facts.trailing_pe,
                    facts.dividend_yield,
                    facts.market_cap,
                    facts.currency,
                    statement.ev_to_ebitda,
                    statement.profit_margin,
                    statement.revenue_growth,
                    statement.debt_to_equity,
                    statement.source,
                    as_of,
                    expense_ratio,
                    facts.country,
                    (
                        json.dumps(dict(allocation.sectors))
                        if allocation and allocation.sectors
                        else None
                    ),
                    json.dumps(dict(allocation.countries))
                    if allocation and allocation.countries
                    else None,
                    dividend_rate,
                ),
            )

    def facts(self, ticker: str) -> tuple[Fundamentals, StatementFacts] | None:
        key = ticker.upper()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM fundamentals WHERE ticker = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        as_of = date.fromisoformat(row["as_of"]) if row["as_of"] else None
        basics = Fundamentals(
            ticker=key,
            name=row["name"],
            sector=row["sector"],
            trailing_pe=row["trailing_pe"],
            dividend_yield=row["dividend_yield"],
            market_cap=row["market_cap"],
            currency=row["currency"],
            country=row["country"] or "",
        )
        statement = StatementFacts(
            trailing_pe=row["trailing_pe"],
            ev_to_ebitda=row["ev_to_ebitda"],
            profit_margin=row["profit_margin"],
            revenue_growth=row["revenue_growth"],
            debt_to_equity=row["debt_to_equity"],
            source=row["source"],
            as_of=as_of,
        )
        return basics, statement

    def save_profile(self, ticker: str, found: Profile) -> None:
        """Save the company facts beside the ratios. Yahoo sometimes answers with only a
        part of them, so a fact missing from the new answer is kept from the saved one."""

        merged = merge_profiles(found, self.profile(ticker))
        with self._connect() as db:
            db.execute(
                "UPDATE fundamentals SET profile = ? WHERE ticker = ?",
                (json.dumps(asdict(merged or found), ensure_ascii=False), ticker.upper()),
            )

    def profile(self, ticker: str) -> Profile | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT profile FROM fundamentals WHERE ticker = ?", (ticker.upper(),)
            ).fetchone()
        if row is None or not row["profile"]:
            return None
        try:
            loaded = json.loads(row["profile"])
        except json.JSONDecodeError:
            return None
        return profile_from_row(loaded) if isinstance(loaded, dict) else None

    def save_company_dates(self, ticker: str, found: CompanyDates) -> None:
        """Replace the saved dates. An answer without any date keeps the earlier ones."""

        if found.empty:
            return
        with self._connect() as db:
            db.execute(
                "UPDATE fundamentals SET calendar = ? WHERE ticker = ?",
                (json.dumps(dates_to_row(found)), ticker.upper()),
            )

    def company_dates(self, ticker: str) -> CompanyDates | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT calendar FROM fundamentals WHERE ticker = ?", (ticker.upper(),)
            ).fetchone()
        if row is None or not row["calendar"]:
            return None
        try:
            loaded = json.loads(row["calendar"])
        except json.JSONDecodeError:
            return None
        return dates_from_row(loaded) if isinstance(loaded, dict) else None

    def save_feed(self, ticker: str, found: SavedFeed) -> None:
        """Save an answer. After a failure the releases of the same address are kept."""

        kept = found
        if found.error:
            earlier = self.feed(ticker)
            if earlier is not None and earlier.address == found.address:
                kept = replace(found, releases=earlier.releases, dropped=earlier.dropped)
        fetched_at = "" if kept.fetched_at is None else kept.fetched_at.isoformat()
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO feeds "
                "(ticker, address, fetched_at, releases, dropped, error) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    ticker.upper(),
                    kept.address,
                    fetched_at,
                    json.dumps([release_to_row(item) for item in kept.releases]),
                    kept.dropped,
                    kept.error,
                ),
            )

    def feed(self, ticker: str) -> SavedFeed | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM feeds WHERE ticker = ?", (ticker.upper(),)).fetchone()
        if row is None:
            return None
        return SavedFeed(
            address=row["address"],
            fetched_at=datetime.fromisoformat(row["fetched_at"]) if row["fetched_at"] else None,
            releases=tuple(release_from_row(item) for item in json.loads(row["releases"])),
            dropped=row["dropped"],
            error=row["error"],
        )

    def expense_ratio(self, ticker: str) -> Charge:
        key = ticker.upper()
        with self._connect() as db:
            row = db.execute(
                "SELECT expense_ratio, as_of FROM fundamentals WHERE ticker = ?",
                (key,),
            ).fetchone()
        if row is None or row["expense_ratio"] is None:
            return Charge(None, "", None)
        as_of = date.fromisoformat(row["as_of"]) if row["as_of"] else None
        return Charge(float(row["expense_ratio"]), "Price source", as_of)

    def dividend_rate(self, ticker: str) -> DividendQuote:
        key = ticker.upper()
        with self._connect() as db:
            row = db.execute(
                "SELECT dividend_rate, as_of FROM fundamentals WHERE ticker = ?",
                (key,),
            ).fetchone()
        if row is None or row["dividend_rate"] is None:
            return DividendQuote(None, "", None)
        as_of = date.fromisoformat(row["as_of"]) if row["as_of"] else None
        return DividendQuote(float(row["dividend_rate"]), "Price source", as_of)

    def allocation(self, ticker: str) -> Allocation | None:
        key = ticker.upper()
        with self._connect() as db:
            row = db.execute(
                "SELECT sector_weights, country_weights, as_of FROM fundamentals WHERE ticker = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        as_of = date.fromisoformat(row["as_of"]) if row["as_of"] else None
        return allocation_from_maps(
            _json_map(row["sector_weights"]),
            _json_map(row["country_weights"]),
            source="Price source",
            as_of=as_of,
        )

    def latest_day(self) -> date | None:
        with self._connect() as db:
            row = db.execute("SELECT MAX(day) AS day FROM bars").fetchone()
        if row is None or row["day"] is None:
            return None
        return date.fromisoformat(row["day"])

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """One transaction, and a closed file after it.

        The ``with`` of sqlite3 ends the transaction but leaves the file open.
        """

        db = sqlite3.connect(self.path)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()


def _json_map(raw: object) -> dict[str, float] | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(loaded, dict):
        return None
    parsed: dict[str, float] = {}
    for key, value in loaded.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            parsed[str(key)] = float(value)
    return parsed or None


class DiskMarket:
    """Prices and fundamentals already saved on this machine. No network."""

    source = "stored"

    def __init__(self, store: PriceStore) -> None:
        self.store = store

    def history(self, ticker: str) -> list[Bar]:
        bars = self.store.bars(ticker)
        if not bars:
            raise MarketDataError(f"no saved prices for {ticker}")
        return bars

    def total_history(self, ticker: str) -> PriceHistory:
        found = self.store.total_history(ticker)
        if found is None:
            raise MarketDataError(f"no saved dividends for {ticker}")
        return found

    def allocation(self, ticker: str) -> Allocation | None:
        return self.store.allocation(ticker)

    def country(self, ticker: str) -> str:
        return self.fundamentals(ticker).country

    def profile(self, ticker: str) -> Profile | None:
        return self.store.profile(ticker)

    def company_dates(self, ticker: str) -> CompanyDates | None:
        return self.store.company_dates(ticker)

    def expense_ratio(self, ticker: str) -> Charge:
        return self.store.expense_ratio(ticker)

    def dividend_rate(self, ticker: str) -> DividendQuote:
        return self.store.dividend_rate(ticker)

    def fundamentals(self, ticker: str) -> Fundamentals:
        found = self.store.facts(ticker)
        if found is None:
            return Fundamentals(
                ticker=ticker.upper(),
                name=ticker.upper(),
                sector="",
                trailing_pe=None,
                dividend_yield=None,
                market_cap=None,
                currency="",
            )
        return found[0]

    def statement(self, ticker: str, *, retrieved: date) -> StatementFacts:
        del retrieved
        found = self.store.facts(ticker)
        if found is None:
            return StatementFacts(None, None, None, None, None, self.source, None)
        return found[1]

    def fx(self, currency: str) -> list[FxBar]:
        code = currency.upper()
        if code == "EUR":
            return []
        bars = self.store.fx(code)
        if not bars:
            raise MarketDataError(f"no saved euro FX series for {code}")
        return bars

    def policy_rate(self) -> PolicyRate:
        return PolicyRate(name="Policy rate", rate=None, as_of=None, source=self.source)


class ReadOnceMarket(DiskMarket):
    """Reads each series once, so a refresh in between cannot mix two versions of it."""

    def __init__(self, store: PriceStore) -> None:
        super().__init__(store)
        self._closes: dict[str, list[Bar]] = {}
        self._totals: dict[str, PriceHistory] = {}
        self._rates: dict[str, list[FxBar]] = {}

    def history(self, ticker: str) -> list[Bar]:
        if ticker not in self._closes:
            self._closes[ticker] = super().history(ticker)
        return list(self._closes[ticker])

    def total_history(self, ticker: str) -> PriceHistory:
        if ticker not in self._totals:
            self._totals[ticker] = super().total_history(ticker)
        return self._totals[ticker]

    def fx(self, currency: str) -> list[FxBar]:
        if currency not in self._rates:
            self._rates[currency] = super().fx(currency)
        return list(self._rates[currency])


def refresh_store(
    store: PriceStore,
    tickers: Sequence[str],
    currencies: Sequence[str],
    *,
    start: date,
    end: date,
    fetch_bars: BarsFetcher,
    fetch_info: InfoFetcher,
    fetch_history: HistoryFetcher | None = None,
) -> RefreshResult:
    """Fetch names in parallel, then write the store on this thread.

    An ISIN is skipped and never passed to ``fetch_bars``. A failed fetch
    leaves the previous rows in place. With ``fetch_history`` the tickers come
    from it, dividends included, and ``fetch_bars`` is used for currencies only.
    """

    saved: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    jobs = [item for item in dict.fromkeys(tickers)]
    fx_jobs = [item.upper() for item in currencies if item.upper() != "EUR"]

    def one_ticker(ticker: str) -> tuple[str, str, object]:
        if _stop.is_set():
            return "stop", ticker, None
        if looks_like_isin(ticker):
            return "skip", ticker, None
        try:
            bars = (fetch_history or fetch_bars)(ticker, start, end)
            info = fetch_info(ticker)
        except (MarketDataError, OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            return "fail", ticker, str(exc)
        return "ok", ticker, (bars, info)

    def one_fx(code: str) -> tuple[str, str, object]:
        if _stop.is_set():
            return "stop", code, None
        try:
            closes = fetch_bars(f"EUR{code}=X", start, end)
        except (MarketDataError, OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            return "fail", code, str(exc)
        bars = [(day, 1.0 / price) for day, price in closes if price > 0]
        return "ok", code, bars

    workers = min(_WORKERS, max(1, len(jobs) + len(fx_jobs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        ticker_rows = list(pool.map(one_ticker, jobs))
        fx_rows = list(pool.map(one_fx, fx_jobs))
    for status, ticker, payload in ticker_rows:
        if status == "skip":
            skipped.append(ticker.upper())
            continue
        if status != "ok" or not isinstance(payload, tuple):
            if status == "fail":
                failed.append(ticker.upper())
            continue
        bars, info = payload
        if isinstance(bars, DownloadedHistory) and bars.adjusted:
            store.replace_history(ticker, bars)
        elif isinstance(bars, list) and bars:
            store.replace_bars(ticker, bars)
        else:
            failed.append(ticker.upper())
            continue
        if isinstance(info, dict):
            key = ticker.upper()
            store.save_facts(
                fundamentals_from_info(key, info),
                statement_from_info(info, source="yfinance", as_of=end),
                expense_ratio_from_info(info),
                allocation_from_info(info),
                dividend_rate_from_info(info),
            )
            store.save_profile(key, profile_from_info(info))
            store.save_company_dates(key, dates_from_info(info, as_of=end))
        saved.append(ticker.upper())
    for status, code, payload in fx_rows:
        if status == "ok" and isinstance(payload, list) and payload:
            store.replace_fx(code, payload)
        elif status == "fail":
            failed.append(code)
    return RefreshResult(tuple(saved), tuple(skipped), tuple(failed))


def release_download_files() -> None:
    """Close the files that finished yfinance threads left open.

    yfinance opens its own cache files in each thread and does not close them.
    They stay open until Python collects the garbage, which can be too late for
    a dashboard that runs for days.
    """

    gc.collect()


def yfinance_bars(symbol: str, start: date, end: date) -> list[tuple[date, float]]:
    """One yfinance close series. An ISIN raises before the download."""

    _refuse_isin(symbol)
    return closes_from_frame(_download(symbol, start, end))


def yfinance_history(symbol: str, start: date, end: date) -> DownloadedHistory:
    """One download with closes, dividends, and splits. An ISIN raises first."""

    _refuse_isin(symbol)
    return history_from_frame(_download(symbol, start, end, adjusted=False, actions=True))


def yfinance_info(ticker: str) -> dict[str, object] | None:
    """Yahoo's info dict, or None when the name has none. An ISIN is refused."""

    _refuse_isin(ticker)
    try:
        info = _ticker_info(ticker)
    except (MarketDataError, OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None
    return info


def schedule_price_refresh(
    store: PriceStore,
    tickers: Sequence[str],
    currencies: Sequence[str],
    *,
    today: date | None = None,
    fetch_bars: BarsFetcher | None = None,
    fetch_info: InfoFetcher | None = None,
) -> None:
    """Start one background refresh. A second call does nothing while it runs."""

    global _running
    end = today or date.today()
    start = end - timedelta(days=REFRESH_DAYS)
    bars_fn = fetch_bars or yfinance_bars
    history_fn = None if fetch_bars else yfinance_history
    info_fn = fetch_info or yfinance_info
    names = list(tickers)
    codes = list(currencies)
    with _lock:
        if _running:
            return
        _running = True
        _stop.clear()

    def job() -> None:
        global _running
        try:
            refresh_store(
                store,
                names,
                codes,
                start=start,
                end=end,
                fetch_bars=bars_fn,
                fetch_info=info_fn,
                fetch_history=history_fn,
            )
        finally:
            release_download_files()
            with _lock:
                _running = False

    threading.Thread(target=job, name="price-refresh", daemon=True).start()


def reset_price_refresh() -> None:
    """Stop a refresh left by a test and allow the next one to start."""

    global _running
    _stop.set()
    with _lock:
        _running = False
    _stop.clear()
