"""Load a portfolio from YAML or CSV.

YAML is the full document: name, euro cash, and holdings. CSV is the same
positions with a ``kind`` column. Private files belong in ``data/private/``,
which is gitignored. The committed examples are fictional.
"""

import csv
from pathlib import Path

import yaml

from investment_signals.plugins.investing.instruments import parse_instrument
from investment_signals.plugins.investing.lookthrough import parse_weights
from investment_signals.plugins.investing.manual_prices import quote_date
from investment_signals.plugins.investing.models import Holding, Portfolio


class PortfolioError(ValueError):
    """The portfolio file is missing a field or breaks a v0.1 constraint."""


def save_portfolio(path: Path, portfolio: Portfolio) -> None:
    """Write a YAML portfolio. Private files belong under ``data/private/``."""

    payload = {
        "name": portfolio.name,
        "base_currency": portfolio.base_currency,
        "cash_eur": portfolio.cash_eur,
        "holdings": [_holding_payload(holding) for holding in portfolio.holdings],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def load_portfolio(path: Path) -> Portfolio:
    """Read a ``.yaml``, ``.yml``, or ``.csv`` portfolio."""

    suffix = path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        return _from_yaml(path)
    if suffix == ".csv":
        return _from_csv(path)
    raise PortfolioError(f"{path.name} must be a .yaml, .yml, or .csv file")


def _from_yaml(path: Path) -> Portfolio:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise PortfolioError(f"{path} must contain a mapping")
    holdings_raw = raw.get("holdings")
    if not isinstance(holdings_raw, list) or not holdings_raw:
        raise PortfolioError(f"{path} needs a non-empty holdings list")
    holdings = [_holding(item, path) for item in holdings_raw]
    cash = raw.get("cash_eur", 0)
    return _portfolio(
        name=str(raw.get("name") or path.stem),
        base_currency=str(raw.get("base_currency") or "EUR"),
        cash_eur=_number(cash, "cash_eur"),
        holdings=holdings,
    )


def _from_csv(path: Path) -> Portfolio:
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    if reader.fieldnames is None or "kind" not in reader.fieldnames:
        raise PortfolioError(f"{path} needs a header with a kind column")
    holdings: list[Holding] = []
    cash = 0.0
    seen_cash = False
    for raw in reader:
        if raw is None or not any((value or "").strip() for value in raw.values()):
            continue
        kind = (raw.get("kind") or "").strip().lower()
        if kind == "cash":
            if seen_cash:
                raise PortfolioError(f"{path} has more than one cash row")
            seen_cash = True
            cash = _number(raw.get("cash_eur") or "0", "cash_eur")
        elif kind == "holding":
            holdings.append(_holding(raw, path))
        else:
            raise PortfolioError(f"{path} has an unknown kind {kind!r}")
    if not holdings:
        raise PortfolioError(f"{path} has no holdings")
    return _portfolio(
        name=path.stem,
        base_currency="EUR",
        cash_eur=cash,
        holdings=holdings,
    )


def _holding(raw: object, path: Path) -> Holding:
    if not isinstance(raw, dict):
        raise PortfolioError(f"{path} has a holding that is not a mapping")
    ticker = str(raw.get("ticker") or "").strip().upper()
    name = str(raw.get("name") or ticker).strip()
    currency = str(raw.get("currency") or "").strip().upper()
    account = str(raw.get("account") or "arvo-osuustili").strip()
    if not ticker or not currency:
        raise PortfolioError(f"{path} has a holding without a ticker or currency")
    shares = _number(raw.get("shares"), "shares")
    cost = _number(raw.get("cost_basis_eur"), "cost_basis_eur")
    if shares <= 0:
        raise PortfolioError(f"{ticker} needs a positive share count")
    if cost < 0:
        raise PortfolioError(f"{ticker} has a negative cost basis")
    try:
        instrument = parse_instrument(raw.get("instrument"), name=name)
    except ValueError as exc:
        raise PortfolioError(str(exc)) from exc
    price_raw = raw.get("price_eur")
    price = None if price_raw in {None, ""} else _number(price_raw, "price_eur")
    try:
        priced_on = quote_date(raw.get("price_date"))
    except ValueError as exc:
        raise PortfolioError(f"{ticker} has a price_date that is not a date") from exc
    if (price is None) != (priced_on is None):
        raise PortfolioError(f"{ticker} needs both price_eur and price_date, or neither")
    charge_raw = raw.get("ongoing_charge_pct")
    charge = None if charge_raw in {None, ""} else _number(charge_raw, "ongoing_charge_pct")
    try:
        charged_on = quote_date(raw.get("ongoing_charge_date"))
    except ValueError as exc:
        raise PortfolioError(f"{ticker} has an ongoing_charge_date that is not a date") from exc
    if (charge is None) != (charged_on is None):
        raise PortfolioError(
            f"{ticker} needs both ongoing_charge_pct and ongoing_charge_date, or neither"
        )
    if charge is not None and (charge < 0 or charge > 10):
        raise PortfolioError(f"{ticker} ongoing_charge_pct must be between 0 and 10")
    sector_weights = _weights(raw.get("sector_weights"), ticker, "sector_weights", sectors=True)
    country_weights = _weights(raw.get("country_weights"), ticker, "country_weights", sectors=False)
    try:
        allocated_on = quote_date(raw.get("allocation_date"))
    except ValueError as exc:
        raise PortfolioError(f"{ticker} has an allocation_date that is not a date") from exc
    if (sector_weights or country_weights) and allocated_on is None:
        raise PortfolioError(f"{ticker} needs allocation_date when a split is entered")
    if allocated_on is not None and not sector_weights and not country_weights:
        raise PortfolioError(f"{ticker} allocation_date needs a sector or country split")
    dividend_raw = raw.get("annual_dividend")
    dividend = None if dividend_raw in {None, ""} else _number(dividend_raw, "annual_dividend")
    try:
        dividend_on = quote_date(raw.get("dividend_date"))
    except ValueError as exc:
        raise PortfolioError(f"{ticker} has a dividend_date that is not a date") from exc
    if (dividend is None) != (dividend_on is None):
        raise PortfolioError(f"{ticker} needs both annual_dividend and dividend_date, or neither")
    if dividend is not None and dividend < 0:
        raise PortfolioError(f"{ticker} annual_dividend cannot be negative")
    return Holding(
        ticker=ticker,
        name=name,
        shares=shares,
        currency=currency,
        cost_basis_eur=cost,
        account=account,
        instrument=instrument,
        isin=str(raw.get("isin") or "").strip(),
        price_eur=price,
        price_date=priced_on,
        ongoing_charge_pct=charge,
        ongoing_charge_date=charged_on,
        sector_weights=sector_weights,
        country_weights=country_weights,
        allocation_date=allocated_on,
        annual_dividend=dividend,
        dividend_date=dividend_on,
    )


def _holding_payload(holding: Holding) -> dict[str, object]:
    payload: dict[str, object] = {
        "ticker": holding.ticker,
        "name": holding.name,
        "shares": holding.shares,
        "currency": holding.currency,
        "cost_basis_eur": holding.cost_basis_eur,
        "account": holding.account,
        "instrument": holding.instrument,
    }
    if holding.isin:
        payload["isin"] = holding.isin
    if holding.price_eur is not None and holding.price_date is not None:
        payload["price_eur"] = holding.price_eur
        payload["price_date"] = holding.price_date.isoformat()
    if holding.ongoing_charge_pct is not None and holding.ongoing_charge_date is not None:
        payload["ongoing_charge_pct"] = holding.ongoing_charge_pct
        payload["ongoing_charge_date"] = holding.ongoing_charge_date.isoformat()
    if holding.allocation_date is not None and (holding.sector_weights or holding.country_weights):
        if holding.sector_weights:
            payload["sector_weights"] = dict(holding.sector_weights)
        if holding.country_weights:
            payload["country_weights"] = dict(holding.country_weights)
        payload["allocation_date"] = holding.allocation_date.isoformat()
    if holding.annual_dividend is not None and holding.dividend_date is not None:
        payload["annual_dividend"] = holding.annual_dividend
        payload["dividend_date"] = holding.dividend_date.isoformat()
    return payload


def _portfolio(
    *,
    name: str,
    base_currency: str,
    cash_eur: float,
    holdings: list[Holding],
) -> Portfolio:
    if base_currency.upper() != "EUR":
        raise PortfolioError("v0.1 reports in EUR. Set base_currency to EUR.")
    if cash_eur < 0:
        raise PortfolioError("cash_eur cannot be negative")
    tickers = [holding.ticker for holding in holdings]
    if len(tickers) != len(set(tickers)):
        raise PortfolioError("each ticker can appear only once in v0.1")
    return Portfolio(
        name=name,
        base_currency="EUR",
        cash_eur=cash_eur,
        holdings=holdings,
    )


def _weights(
    raw: object, ticker: str, label: str, *, sectors: bool
) -> tuple[tuple[str, float], ...]:
    if raw is None or raw == "":
        return ()
    parsed = parse_weights(raw, sectors=sectors)
    if parsed is None:
        raise PortfolioError(
            f"{ticker} {label} must be names with positive weights that add up to about 1"
        )
    return parsed


def _number(value: object, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise PortfolioError(f"{label} is missing")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError as exc:
            raise PortfolioError(f"{label} is not a number") from exc
    raise PortfolioError(f"{label} is not a number")
