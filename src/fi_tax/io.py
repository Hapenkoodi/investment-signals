"""CSV transactions and a plain-text tax report."""

import csv
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from fi_tax.errors import TaxInputError
from fi_tax.models import SaleResult, TaxReport, Transaction, YearResult
from fi_tax.rates import NOT_TAX_ADVICE

COLUMNS = (
    "trade_date",
    "account",
    "ticker",
    "action",
    "quantity",
    "unit_price",
    "gross_amount",
    "currency",
    "fee",
    "fx_rate_to_eur",
    "withholding_tax",
    "account_value_eur",
    "net_deposits_eur",
    "notes",
    "listed",
)

_OPTIONAL_DECIMALS = (
    "unit_price",
    "gross_amount",
    "account_value_eur",
    "net_deposits_eur",
)
_ZERO_DECIMALS = ("quantity", "fee", "withholding_tax")


def load_transactions(path: Path) -> list[Transaction]:
    """Read the v0.1 transactions CSV.

    The header row is required. Empty optional amounts are treated as missing.
    ``listed`` defaults to true when the column is absent or blank. Same-day
    rows keep the file order, which is the FIFO order for that day.
    """

    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    if reader.fieldnames is None:
        raise TaxInputError(f"{path} has no header row")
    missing = {"trade_date", "account", "ticker", "action", "currency", "fx_rate_to_eur"} - set(
        reader.fieldnames
    )
    if missing:
        raise TaxInputError(f"{path} is missing columns: {', '.join(sorted(missing))}")
    rows: list[Transaction] = []
    for index, raw in enumerate(reader, start=2):
        if raw is None or not any((value or "").strip() for value in raw.values()):
            continue
        payload = _payload(raw, index)
        try:
            rows.append(Transaction.model_validate(payload))
        except ValidationError as exc:
            raise TaxInputError(f"{path}:{index}: {exc}") from exc
    if not rows:
        raise TaxInputError(f"{path} has no transactions")
    return rows


def render_tax_report(report: TaxReport) -> str:
    """Render a year-by-year report. Every figure was computed in code."""

    lines = [
        "# Finnish investment tax sketch",
        "",
        NOT_TAX_ADVICE,
        "",
        "FIFO is applied inside each account. For each lot the deduction is the",
        "larger of the actual cost and the deemed acquisition cost",
        "(hankintameno-olettama): 20 percent of the selling price, or 40 percent",
        "after ten years. Equity savings account disposals are not taxed here;",
        "withdrawals are taxed on the profit share.",
        "",
    ]
    if not report.sales and not report.dividends and not report.withdrawals:
        lines.append("No taxable events.")
        return "\n".join(lines) + "\n"

    lines.append("## Disposals")
    lines.append("")
    lines.append("| Date | Account | Ticker | Quantity | Proceeds EUR | Method | Gain EUR |")
    lines.append("| --- | --- | --- | ---: | ---: | --- | ---: |")
    for sale in report.sales:
        lines.append(
            "| "
            + " | ".join(
                [
                    sale.sold_on.isoformat(),
                    sale.account,
                    sale.ticker,
                    _qty(sale.quantity),
                    _eur(sale.proceeds_eur),
                    _sale_method(sale),
                    _eur(sale.calculated_gain_eur),
                ]
            )
            + " |"
        )
    lines.append("")
    if any(len(sale.slices) > 1 for sale in report.sales):
        lines.append("### Lots")
        lines.append("")
        lines.append("| Sold | Ticker | Acquired | Quantity | Method | Gain EUR |")
        lines.append("| --- | --- | --- | ---: | --- | ---: |")
        for sale in report.sales:
            for slice_ in sale.slices:
                lines.append(
                    f"| {slice_.sold_on.isoformat()} | {slice_.ticker} | "
                    f"{slice_.acquired_on.isoformat()} | {_qty(slice_.quantity)} | "
                    f"{slice_.method} | {_eur(slice_.gain_eur)} |"
                )
        lines.append("")

    if report.dividends:
        lines.extend(
            [
                "## Dividends",
                "",
                "| Date | Ticker | Gross EUR | Taxable EUR | Withholding EUR |",
                "| --- | --- | ---: | ---: | ---: |",
            ]
        )
        for dividend in report.dividends:
            lines.append(
                f"| {dividend.paid_on.isoformat()} | {dividend.ticker} | "
                f"{_eur(dividend.gross_eur)} | {_eur(dividend.taxable_eur)} | "
                f"{_eur(dividend.withholding_eur)} |"
            )
        lines.append("")

    if report.withdrawals:
        lines.extend(
            [
                "## Equity savings withdrawals",
                "",
                "| Date | Account | Withdrawal EUR | Taxable EUR | Capital EUR |",
                "| --- | --- | ---: | ---: | ---: |",
            ]
        )
        for withdrawal in report.withdrawals:
            lines.append(
                f"| {withdrawal.withdrawn_on.isoformat()} | {withdrawal.account} | "
                f"{_eur(withdrawal.withdrawal_eur)} | {_eur(withdrawal.taxable_eur)} | "
                f"{_eur(withdrawal.capital_eur)} |"
            )
        lines.append("")

    lines.extend(
        [
            "## Tax by year",
            "",
            "| Year | Taxable income EUR | Tax EUR | Foreign credit EUR | Tax after credit EUR |",
            "| ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for year in report.years:
        lines.append(
            f"| {year.year} | {_eur(year.taxable_capital_income_eur)} | "
            f"{_eur(year.tax_before_credit_eur)} | {_eur(year.foreign_tax_credit_eur)} | "
            f"{_eur(year.tax_after_credit_eur)} |"
        )
        notes = _year_notes(year)
        if notes:
            lines.append("")
            lines.extend(f"- {year.year}: {note}" for note in notes)
            lines.append("")
    lines.append("")
    lines.append(NOT_TAX_ADVICE)
    lines.append("")
    return "\n".join(lines)


def _payload(raw: dict[str, str | None], row_number: int) -> dict[str, object]:
    def cell(name: str) -> str:
        value = raw.get(name)
        return "" if value is None else value.strip()

    payload: dict[str, object] = {
        "trade_date": cell("trade_date"),
        "account": cell("account"),
        "ticker": cell("ticker"),
        "action": cell("action"),
        "currency": cell("currency"),
        "fx_rate_to_eur": cell("fx_rate_to_eur"),
        "notes": cell("notes"),
        "source_row": row_number,
    }
    for name in _ZERO_DECIMALS:
        payload[name] = cell(name) or "0"
    for name in _OPTIONAL_DECIMALS:
        text = cell(name)
        payload[name] = text or None
    listed = cell("listed").lower()
    if listed in {"", "true", "yes", "1"}:
        payload["listed"] = True
    elif listed in {"false", "no", "0"}:
        payload["listed"] = False
    else:
        raise TaxInputError(f"row {row_number}: listed must be true or false")
    return payload


def _sale_method(sale: SaleResult) -> str:
    if sale.inside_equity_savings_account:
        return f"{sale.methods}, equity savings account"
    return sale.methods


def _year_notes(year: YearResult) -> list[str]:
    notes: list[str] = []
    if year.small_disposal_exemption:
        notes.append("selling prices are within the 1,000 euro exemption, so gains are not taxed")
    if year.losses_nondeductible:
        notes.append("losses are non-deductible under the paired 1,000 euro rule")
    if year.remaining_losses:
        rendered = ", ".join(
            f"{carry.origin_year} {_eur(carry.amount_eur)} EUR" for carry in year.remaining_losses
        )
        notes.append(f"loss carryforward remaining: {rendered}")
    return notes


def _eur(value: Decimal) -> str:
    return f"{value:.2f}"


def _qty(value: Decimal) -> str:
    rendered = f"{value:.4f}".rstrip("0").rstrip(".")
    return rendered or "0"
