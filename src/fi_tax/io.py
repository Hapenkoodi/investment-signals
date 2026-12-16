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
    "instrument",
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

    The header row is required. A file with only the header means no trades
    yet and returns an empty list. Empty optional amounts are treated as missing.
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
    # A header with no rows means no trades yet. The tax section is then empty.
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
    if report.sales:
        lines.extend(
            [
                "### Cost method by lot",
                "",
                "The chosen method is the larger deduction, which gives the lower taxable gain.",
                "Deemed acquisition cost replaces both the purchase cost and the selling expenses.",
                "",
                "| Sold | Ticker | Acquired | Proceeds | Actual | Deemed | Chosen | Gain |",
                "| --- | --- | --- | ---: | ---: | ---: | --- | ---: |",
            ]
        )
        for sale in report.sales:
            for slice_ in sale.slices:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            slice_.sold_on.isoformat(),
                            slice_.ticker,
                            slice_.acquired_on.isoformat(),
                            _eur(slice_.proceeds_eur),
                            _eur(slice_.actual_deduction_eur),
                            _eur(slice_.deemed_deduction_eur),
                            slice_.method,
                            _eur(slice_.gain_eur),
                        ]
                    )
                    + " |"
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

    if report.closures:
        lines.extend(
            [
                "## Equity savings closures",
                "",
                "| Date | Account | Withdrawn EUR | Taxable EUR | Deductible loss EUR |",
                "| --- | --- | ---: | ---: | ---: |",
            ]
        )
        for closure in report.closures:
            lines.append(
                f"| {closure.closed_on.isoformat()} | {closure.account} | "
                f"{_eur(closure.withdrawal_eur)} | {_eur(closure.taxable_eur)} | "
                f"{_eur(closure.deductible_loss_eur)} |"
            )
        lines.append("")
        lines.append(
            "The deductible loss is net deposits that the final withdrawal does not "
            "return as capital. It is outside the 1,000 euro disposal rule."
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
    lines.extend(
        [
            "",
            "Foreign tax credit, when shown, is capped at the Finnish tax on that "
            "taxable dividend. Treaty withholding ceilings and the overall credit "
            "limit are not applied.",
            "",
            NOT_TAX_ADVICE,
            "",
        ]
    )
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
    if "instrument" in raw:
        payload["instrument"] = cell("instrument")
    return payload


def _sale_method(sale: SaleResult) -> str:
    if sale.inside_equity_savings_account:
        return f"{sale.methods}, equity savings account"
    return sale.methods


def _year_notes(year: YearResult) -> list[str]:
    notes: list[str] = []
    if year.small_disposal_exemption and year.losses_nondeductible:
        notes.append(
            "selling prices and acquisition costs are both at most 1,000 euros, "
            "so gains are not taxed and share-sale losses are not deductible"
        )
    elif year.small_disposal_exemption and year.calculated_losses_eur > 0:
        notes.append(
            "selling prices are at most 1,000 euros, so gains are not taxed. "
            "The loss stays deductible because acquisition costs exceed 1,000 euros, "
            "and it is not netted against the exempt gain"
        )
    elif year.small_disposal_exemption:
        notes.append("selling prices are at most 1,000 euros, so gains are not taxed")
    if year.closure_loss_eur > 0:
        notes.append(
            "equity-savings closure loss "
            f"{_eur(year.closure_loss_eur)} EUR is deductible and is outside "
            "the 1,000 euro disposal rule"
        )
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
