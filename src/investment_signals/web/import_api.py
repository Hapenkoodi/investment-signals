"""The import API: another system sends trades and prices.

The gate in ``web/login.py`` has checked the key before a request gets here. The
app has no document pages of its own, because those would load scripts from
another site. The dashboard's own page shows the same description.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from starlette.exceptions import HTTPException

from fi_tax.models import Transaction
from investment_signals import __version__
from investment_signals.web.api_keys import ApiKey, refusal
from investment_signals.web.import_trades import (
    Outcome,
    Refused,
    RowNote,
    SentPrice,
    log_delivery,
    save_prices,
    save_trades,
)
from investment_signals.web.ledger import Account, Currency, TradeAction, clean_ticker, explain
from investment_signals.web.paths import WebPaths, api_log_path

MOST_ROWS = 1000
_MOST_ERRORS = 50

Amount = Annotated[Decimal, Field(ge=0, max_digits=24, decimal_places=10)]
Positive = Annotated[Decimal, Field(gt=0, max_digits=24, decimal_places=10)]
Ticker = Annotated[
    str, Field(min_length=1, max_length=16, description="The ticker, or the ISIN of a holding.")
]


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("ticker", check_fields=False)
    @classmethod
    def _ticker(cls, value: str) -> str:
        return clean_ticker(value)

    @field_validator("date", check_fields=False)
    @classmethod
    def _not_later(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("The date is in the future.")
        return value


class TradeIn(_Row):
    """A buy, a sale, or a dividend. Amounts can be numbers or texts, such as "12.50"."""

    id: str = Field(
        pattern=r"^[A-Za-z0-9._:-]{1,64}$",
        description="Your own id of the trade. The same id is saved only once.",
    )
    date: date
    ticker: Ticker
    action: TradeAction
    account: Account = "arvo-osuustili"
    quantity: Amount = Field(default=Decimal("0"), description="Needed for a buy and a sale.")
    unit_price: Amount | None = Field(default=None, description="Needed for a buy and a sale.")
    gross_amount: Amount | None = Field(default=None, description="Needed for a dividend.")
    currency: Currency = "EUR"
    fx_rate_to_eur: Positive | None = Field(
        default=None, description="Euros for one unit of the currency. Needed unless it is EUR."
    )
    fee: Amount = Decimal("0")
    withholding_tax: Amount = Decimal("0")
    instrument: Literal["stock", "etf", "fund"] = "stock"

    @model_validator(mode="after")
    def _is_a_trade(self) -> Self:
        if self.currency != "EUR" and self.fx_rate_to_eur is None:
            raise ValueError("fx_rate_to_eur is needed when the currency is not EUR")
        if self.currency == "EUR" and self.fx_rate_to_eur not in {None, Decimal(1)}:
            raise ValueError("fx_rate_to_eur has to be 1 for EUR, or left out")
        try:
            self.as_transaction()
        except ValidationError as exc:
            raise ValueError(explain(exc)) from exc
        return self

    def as_transaction(self) -> Transaction:
        fields = self.model_dump(exclude={"id", "date"})
        fields["fx_rate_to_eur"] = self.fx_rate_to_eur or Decimal(1)
        return Transaction.model_validate({**fields, "trade_date": self.date})


class PriceIn(_Row):
    """The euro price of one unit of a security that you own."""

    ticker: Ticker
    price_eur: Positive
    date: date


class TradesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trades: list[TradeIn] = Field(min_length=1, max_length=MOST_ROWS)


class PricesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prices: list[PriceIn] = Field(min_length=1, max_length=MOST_ROWS)


class RowMessage(BaseModel):
    """A message about one row."""

    row: int = Field(description="The row, counted from 1. 0 means the whole request.")
    field: str
    message: str


class ImportResult(BaseModel):
    """What was saved, or with dry_run what would be."""

    dry_run: bool
    saved: int
    unchanged: int = Field(description="Rows that were already saved, or older than the saved.")
    warnings: list[RowMessage]


class Problem(BaseModel):
    """Nothing was saved."""

    error: str
    errors: list[RowMessage]


class Status(BaseModel):
    name: str = Field(description="The name of your key.")
    may_send: list[str]
    version: str


DryRun = Annotated[
    bool, Query(description="Check the rows and tell what would change. Nothing is saved.")
]
_bearer = HTTPBearer(auto_error=False, description="The key from: investment-signals api add")
_REFUSALS: dict[int | str, dict[str, Any]] = {
    401: {"model": Problem, "description": "The key is missing or wrong."},
    403: {"model": Problem, "description": "The key may not send this."},
    409: {"model": Problem, "description": "A saved file on the server cannot be read."},
    413: {"model": Problem, "description": "The request is larger than 1 MB."},
    422: {"model": Problem, "description": "A row is wrong. Every wrong row is listed."},
    429: {"model": Problem, "description": "Too many requests. Wait a minute."},
}


def _key(
    request: Request, _shown: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> ApiKey:
    found = request.scope.get("state", {}).get("api_key")
    if not isinstance(found, ApiKey):
        raise HTTPException(401, "Send a valid key.")
    return found


def _may_send(kind: str) -> Callable[..., ApiKey]:
    def check(key: Annotated[ApiKey, Depends(_key)]) -> ApiKey:
        if kind not in key.scopes:
            raise HTTPException(403, f"This key may not send {kind}.")
        return key

    return check


_TradesKey = Annotated[ApiKey, Depends(_may_send("trades"))]
_PricesKey = Annotated[ApiKey, Depends(_may_send("prices"))]


def create_import_api(paths: WebPaths) -> FastAPI:
    """The app that the dashboard mounts at ``/api/v1``."""

    api = FastAPI(
        title="Investment Signals import API",
        version="1",
        description="Send trades and prices from another system.",
        openapi_url=None,
        servers=[{"url": "/api/v1"}],
        root_path_in_servers=False,
    )

    @api.exception_handler(RequestValidationError)
    async def wrong_rows(_request: Request, exc: RequestValidationError) -> JSONResponse:
        rows = [_row_message(item) for item in exc.errors()[:_MOST_ERRORS]]
        return _problem(422, "Nothing was saved. Correct the rows and send them again.", rows)

    @api.exception_handler(Refused)
    async def refused(_request: Request, exc: Refused) -> JSONResponse:
        rows = [_message(item) for item in exc.rows[:_MOST_ERRORS]]
        return _problem(exc.status, str(exc), rows)

    @api.exception_handler(HTTPException)
    async def failed(_request: Request, exc: HTTPException) -> Any:
        return refusal(exc.status_code, str(exc.detail))

    def finish(key: ApiKey, kind: str, outcome: Outcome, dry_run: bool) -> ImportResult:
        if not dry_run:
            # The data is saved already, so a full disk here must not look like a failure.
            with contextlib.suppress(OSError):
                log_delivery(api_log_path(paths), key.name, kind, outcome)
        return ImportResult(
            dry_run=dry_run,
            saved=outcome.saved,
            unchanged=outcome.unchanged,
            warnings=[_message(item) for item in outcome.warnings],
        )

    @api.get("/status", summary="Try the key", responses=_only(401, 429))
    async def status(key: Annotated[ApiKey, Depends(_key)]) -> Status:
        return Status(name=key.name, may_send=list(key.scopes), version=__version__)

    # These are async like the forms of the dashboard, so two of them never write at once.
    @api.post("/trades", summary="Send trades and dividends", responses=_REFUSALS)
    async def trades(
        body: TradesIn,
        key: _TradesKey,
        dry_run: DryRun = False,
    ) -> ImportResult:
        outcome = save_trades(
            paths.portfolio_path,
            paths.transactions_path,
            key.name,
            [(item.id, item.as_transaction()) for item in body.trades],
            dry_run=dry_run,
        )
        return finish(key, "trades", outcome, dry_run)

    @api.post("/prices", summary="Send euro prices", responses=_REFUSALS)
    async def prices(
        body: PricesIn,
        key: _PricesKey,
        dry_run: DryRun = False,
    ) -> ImportResult:
        outcome = save_prices(
            paths.portfolio_path,
            paths.transactions_path,
            [SentPrice(item.ticker, item.price_eur, item.date) for item in body.prices],
            dry_run=dry_run,
        )
        return finish(key, "prices", outcome, dry_run)

    return api


def _only(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: _REFUSALS[code] for code in codes}


def _message(item: RowNote) -> RowMessage:
    return RowMessage(row=item.row, field=item.field, message=item.message)


def _row_message(error: dict[str, Any]) -> RowMessage:
    # The place is ("body", "trades", 0, "quantity"). The value is not repeated in the answer.
    place = list(error["loc"])[1:]
    row = next((item + 1 for item in place if isinstance(item, int)), 0)
    names = [str(item) for item in place if not isinstance(item, int)]
    text = str(error["msg"]).removeprefix("Value error, ")
    return RowMessage(row=row, field=".".join(names[1:] if row else names), message=text)


def _problem(status: int, message: str, rows: list[RowMessage]) -> JSONResponse:
    return JSONResponse(Problem(error=message, errors=rows).model_dump(), status_code=status)


# The description for people


class FieldHelp(BaseModel):
    name: str
    kind: str
    needed: bool
    text: str


class CallHelp(BaseModel):
    method: str
    path: str
    summary: str
    fields: list[FieldHelp]


def describe(schema: dict[str, Any]) -> list[CallHelp]:
    """The calls and the fields of their rows, read from the OpenAPI description."""

    models = schema["components"]["schemas"]
    calls = []
    for path, methods in schema["paths"].items():
        for method, call in methods.items():
            fields: list[FieldHelp] = []
            if "requestBody" in call:
                ref = call["requestBody"]["content"]["application/json"]["schema"]["$ref"]
                rows = next(iter(models[_name(ref)]["properties"].values()))
                row = models[_name(rows["items"]["$ref"])]
                needed = row.get("required", [])
                fields = [
                    FieldHelp(
                        name=name,
                        kind=_kind(item),
                        needed=name in needed,
                        text=item.get("description") or _default(item),
                    )
                    for name, item in row["properties"].items()
                ]
            calls.append(
                CallHelp(
                    method=method.upper(),
                    path=f"/api/v1{path}",
                    summary=call["summary"],
                    fields=fields,
                )
            )
    return calls


def _name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def _default(item: dict[str, Any]) -> str:
    return f"{item['default']} when left out." if item.get("default") else ""


def _kind(item: dict[str, Any]) -> str:
    if "enum" in item:
        return ", ".join(item["enum"])
    kinds = {part.get("type") for part in item.get("anyOf", [item])}
    if "number" in kinds:
        return "number"
    return "date, such as 2026-01-31" if item.get("format") == "date" else "text"
