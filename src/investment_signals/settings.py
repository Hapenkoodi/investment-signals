"""Non-secret settings for the local app.

Precedence for each value is the environment variable, then
``data/private/settings.yaml``, then the default in this module. One exception:
when ``POE_REASONING_EFFORT`` is set, even to an empty string, that value is
used and the file is not consulted. An empty value omits the field. The API
key is never read from or written to the settings file.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Literal, get_args
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

ProviderName = Literal["fake", "poe"]
# "auto" is Poe when its key is set, and otherwise the fake provider.
ProviderChoice = Literal["auto", "fake", "poe"]
MarketName = Literal["fixture", "yfinance"]
MentionName = Literal["none", "gdelt"]
ThemeName = Literal["dark", "light"]
CurrencyName = Literal["EUR", "USD", "SEK"]
BenchmarkName = Literal["none", "msci_world", "sp500", "omx_helsinki", "omxh25"]
_TRUE = {"1", "true", "yes", "on"}
_EFFORTS = {"", "low", "medium", "high"}


class SettingsError(ValueError):
    """The settings file or a submitted value cannot be used."""


class StoredSettings(BaseModel):
    """What ``settings.yaml`` may contain. Secrets are not fields."""

    brief_provider: ProviderChoice = "auto"
    brief_on_start: bool = True
    poe_model: str = ""
    poe_models: str = ""
    monthly_point_limit: int | None = None
    reasoning_effort: str = "low"
    web_search: bool = False
    market: MarketName = "fixture"
    include_watchlist: bool = False
    company_feed: bool = True
    holdings_from_transactions: bool = False
    theme: ThemeName = "dark"
    base_currency: CurrencyName = "EUR"
    benchmark: BenchmarkName = "msci_world"
    import_reminder: bool = False
    last_nordnet_import: date | None = None
    mention_trend_source: MentionName = "none"
    dashboard_url: str = ""

    @field_validator("dashboard_url")
    @classmethod
    def _address(cls, value: str) -> str:
        return dashboard_address(value)

    @field_validator("poe_model", "poe_models")
    @classmethod
    def _short(cls, value: str) -> str:
        text = value.strip()
        if len(text) > 400:
            raise ValueError("The model text is too long.")
        return text

    @field_validator("reasoning_effort")
    @classmethod
    def _effort(cls, value: str) -> str:
        text = value.strip().lower()
        if text not in _EFFORTS:
            raise ValueError("Reasoning effort must be low, medium, high, or empty.")
        return text

    @field_validator("monthly_point_limit")
    @classmethod
    def _limit(cls, value: int | None) -> int | None:
        if value is not None and value < 0:
            raise ValueError("The monthly point cap cannot be negative.")
        return value


class EffectiveSettings(BaseModel):
    """The values the process will use, after precedence."""

    provider: ProviderName
    brief_on_start: bool
    poe_model: str
    poe_models: str
    monthly_point_limit: int | None
    reasoning_effort: str
    web_search: bool
    market: MarketName
    include_watchlist: bool
    company_feed: bool
    holdings_from_transactions: bool
    theme: ThemeName
    base_currency: CurrencyName
    benchmark: BenchmarkName
    dashboard_url: str
    overrides: dict[str, str] = Field(default_factory=dict)
    api_key_set: bool = False


def dashboard_address(text: str) -> str:
    """The address a link to this dashboard starts with, or nothing. Raises ``ValueError``."""

    address = text.strip().rstrip("/")
    if not address:
        return ""
    problem = "The dashboard address must look like http://192.0.2.10:8000."
    try:
        parts = urlsplit(address)
        _ = parts.port
    except ValueError as exc:
        raise ValueError(problem) from exc
    plain = not (parts.username or parts.password or parts.query or parts.fragment)
    if parts.scheme not in {"http", "https"} or not parts.hostname or not plain:
        raise ValueError(problem)
    if len(address) > 200 or any(char.isspace() or char in "<>\"'()[]`*" for char in address):
        raise ValueError(problem)
    return address


def load_stored(path: Path) -> StoredSettings:
    """Read the settings file. A missing file is the defaults."""

    if not path.exists():
        return StoredSettings()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return StoredSettings()
    if not isinstance(raw, dict):
        raise SettingsError("settings.yaml must be a mapping.")
    cleaned = {
        key: value for key, value in raw.items() if key not in {"poe_api_key", "POE_API_KEY"}
    }
    # Before 0.7.5 every save wrote ``provider: fake``, chosen or not, so only Poe is kept.
    if cleaned.pop("provider", None) == "poe":
        cleaned.setdefault("brief_provider", "poe")
    try:
        return StoredSettings.model_validate(cleaned)
    except ValidationError as exc:
        raise SettingsError(_first(exc)) from exc


def save_stored(path: Path, settings: StoredSettings) -> None:
    """Write settings. The API key is not a field and is not written."""

    payload = settings.model_dump()
    payload.pop("poe_api_key", None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def try_stored(path: Path) -> tuple[StoredSettings, str]:
    """Return stored settings, or the defaults and an error message."""

    try:
        return load_stored(path), ""
    except SettingsError as exc:
        return StoredSettings(), str(exc)


def effective_settings(stored: StoredSettings) -> EffectiveSettings:
    """Apply environment variables over the stored file."""

    overrides: dict[str, str] = {}
    provider = _choice(
        "INVESTMENT_PROVIDER",
        stored.brief_provider,
        set(get_args(ProviderChoice)),
        overrides,
        "provider",
    )
    api_key_set = _nonempty("POE_API_KEY")
    if provider == "auto":
        provider = "poe" if api_key_set else "fake"
    on_start, on_start_over = _bool_env("INVESTMENT_BRIEF_ON_START", stored.brief_on_start)
    if on_start_over:
        overrides["brief_on_start"] = "INVESTMENT_BRIEF_ON_START"
    market = _choice(
        "INVESTMENT_MARKET", stored.market, {"fixture", "yfinance"}, overrides, "market"
    )
    theme = _choice("INVESTMENT_THEME", stored.theme, {"dark", "light"}, overrides, "theme")
    currency = _choice(
        "INVESTMENT_BASE_CURRENCY",
        stored.base_currency,
        {"EUR", "USD", "SEK"},
        overrides,
        "base_currency",
    )
    benchmark = _choice(
        "INVESTMENT_BENCHMARK",
        stored.benchmark,
        set(get_args(BenchmarkName)),
        overrides,
        "benchmark",
    )
    include, include_over = _bool_env("INVESTMENT_INCLUDE_WATCHLIST", stored.include_watchlist)
    if include_over:
        overrides["include_watchlist"] = "INVESTMENT_INCLUDE_WATCHLIST"
    feed, feed_over = _bool_env("INVESTMENT_COMPANY_FEED", stored.company_feed)
    if feed_over:
        overrides["company_feed"] = "INVESTMENT_COMPANY_FEED"
    from_trades, from_trades_over = _bool_env(
        "INVESTMENT_HOLDINGS_FROM_TRANSACTIONS", stored.holdings_from_transactions
    )
    if from_trades_over:
        overrides["holdings_from_transactions"] = "INVESTMENT_HOLDINGS_FROM_TRANSACTIONS"
    search, search_over = _bool_env("POE_WEB_SEARCH", stored.web_search)
    if search_over:
        overrides["web_search"] = "POE_WEB_SEARCH"
    model = stored.poe_model
    if _nonempty("POE_MODEL"):
        model = os.environ["POE_MODEL"].strip()
        overrides["poe_model"] = "POE_MODEL"
    models = stored.poe_models
    if _nonempty("POE_MODELS"):
        models = os.environ["POE_MODELS"].strip()
        overrides["poe_models"] = "POE_MODELS"
    address = stored.dashboard_url
    if _nonempty("INVESTMENT_DASHBOARD_URL"):
        try:
            address = dashboard_address(os.environ["INVESTMENT_DASHBOARD_URL"])
        except ValueError as exc:
            raise SettingsError(f"INVESTMENT_DASHBOARD_URL: {exc}") from exc
        overrides["dashboard_url"] = "INVESTMENT_DASHBOARD_URL"
    limit: int | None = stored.monthly_point_limit
    if _nonempty("POE_MONTHLY_POINT_LIMIT"):
        raw_limit = os.environ["POE_MONTHLY_POINT_LIMIT"].strip()
        try:
            parsed = int(raw_limit)
        except ValueError as exc:
            raise SettingsError("POE_MONTHLY_POINT_LIMIT must be a whole number.") from exc
        if parsed < 0:
            raise SettingsError("POE_MONTHLY_POINT_LIMIT cannot be negative.")
        limit = parsed
        overrides["monthly_point_limit"] = "POE_MONTHLY_POINT_LIMIT"
    if "POE_REASONING_EFFORT" in os.environ:
        effort = os.environ["POE_REASONING_EFFORT"].strip().lower()
        if effort not in _EFFORTS:
            raise SettingsError("POE_REASONING_EFFORT must be low, medium, high, or empty.")
        overrides["reasoning_effort"] = "POE_REASONING_EFFORT"
    else:
        effort = stored.reasoning_effort
    return EffectiveSettings(
        provider=provider,  # type: ignore[arg-type]
        brief_on_start=on_start,
        poe_model=model,
        poe_models=models,
        monthly_point_limit=limit,
        reasoning_effort=effort,
        web_search=search,
        market=market,  # type: ignore[arg-type]
        include_watchlist=include,
        company_feed=feed,
        holdings_from_transactions=from_trades,
        theme=theme,  # type: ignore[arg-type]
        base_currency=currency,  # type: ignore[arg-type]
        benchmark=benchmark,  # type: ignore[arg-type]
        dashboard_url=address,
        overrides=overrides,
        api_key_set=api_key_set,
    )


def _nonempty(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def _choice(
    env: str,
    fallback: str,
    allowed: set[str],
    overrides: dict[str, str],
    field: str,
) -> str:
    raw = os.getenv(env, "").strip()
    if not raw:
        return fallback
    if raw not in allowed:
        raise SettingsError(f"{env} must be one of {', '.join(sorted(allowed))}.")
    overrides[field] = env
    return raw


def _bool_env(name: str, fallback: bool) -> tuple[bool, bool]:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return fallback, False
    return raw in _TRUE, True


def _first(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Check the settings."
    return str(errors[0].get("msg", "Check the settings.")).removeprefix("Value error, ")
