"""Year-end tax page. Figures come from fi_tax, not from a model."""

from dataclasses import dataclass
from datetime import date

from fi_tax import calculate_taxes, load_transactions
from fi_tax.errors import TaxInputError
from fi_tax.year_end import (
    FORM_9A_SOURCE,
    DisposalLot,
    YearEnd,
    available_years,
    build_year_end,
    form_9a_csv,
)
from investment_signals.web.format import money
from investment_signals.web.paths import WebPaths


@dataclass(frozen=True)
class LotRow:
    ticker: str
    quantity: str
    sold_on: str
    acquired_on: str
    proceeds: str
    method: str
    result: str
    result_class: str


@dataclass(frozen=True)
class LossRow:
    year: int
    amount: str


@dataclass(frozen=True)
class TaxYearPage:
    year: int
    years: tuple[int, ...]
    proceeds: str
    gains: str
    losses: str
    taxable_gains: str
    deductible_losses: str
    headroom: str
    threshold: str
    loss_used: str
    remaining: tuple[LossRow, ...]
    lots: tuple[LotRow, ...]
    error: str
    note: str
    csv_text: str


def load_tax_year(paths: WebPaths, year: int | None, *, today: date | None = None) -> TaxYearPage:
    """Build the year-end page for ``year``, or for the calendar year."""

    current = today or date.today()
    report = None
    error = ""
    if paths.transactions_path.exists():
        try:
            report = calculate_taxes(load_transactions(paths.transactions_path))
        except TaxInputError as exc:
            error = str(exc)
    years = available_years(report, today=current)
    chosen = year if year in years else current.year
    if chosen not in years:
        years = tuple(sorted((*years, chosen), reverse=True))
    summary = build_year_end(report, chosen)
    return _page(summary, years, error)


def _page(summary: YearEnd, years: tuple[int, ...], error: str) -> TaxYearPage:
    if summary.small_disposal_exemption and summary.losses_nondeductible:
        threshold = (
            "Selling prices and acquisition costs are both at most 1,000 EUR. "
            "Gains are not taxed and share-sale losses are not deductible."
        )
    elif summary.small_disposal_exemption:
        threshold = (
            "Selling prices are at most 1,000 EUR, so gains are not taxed. "
            "Losses stay deductible because acquisition costs are above 1,000 EUR."
        )
    elif summary.has_year:
        threshold = (
            "Selling prices are above 1,000 EUR, so the small-sales exemption does not apply. "
            f"Headroom under the limit is {money(float(summary.headroom_eur))}."
        )
    else:
        threshold = "This year has no disposals in the transaction file."
    lots = tuple(_lot(item) for item in summary.lots)
    remaining = tuple(
        LossRow(item.origin_year, money(float(item.amount_eur)))
        for item in summary.remaining_losses
        if item.amount_eur > 0
    )
    return TaxYearPage(
        year=summary.year,
        years=years,
        proceeds=money(float(summary.proceeds_eur)),
        gains=money(float(summary.calculated_gains_eur)),
        losses=money(float(summary.calculated_losses_eur)),
        taxable_gains=money(float(summary.taxable_gains_after_rule_eur)),
        deductible_losses=money(float(summary.deductible_losses_after_rule_eur)),
        headroom=money(float(summary.headroom_eur)),
        threshold=threshold,
        loss_used=money(float(summary.loss_used_eur)),
        remaining=remaining,
        lots=lots,
        error=error,
        note=FORM_9A_SOURCE,
        csv_text=form_9a_csv(summary),
    )


def _lot(lot: DisposalLot) -> LotRow:
    tone = "up" if lot.gain_eur > 0 else "down" if lot.gain_eur < 0 else ""
    quantity = format(lot.quantity, "f").rstrip("0").rstrip(".") or "0"
    return LotRow(
        ticker=lot.ticker,
        quantity=quantity,
        sold_on=lot.sold_on.isoformat(),
        acquired_on=lot.acquired_on.isoformat(),
        proceeds=money(float(lot.proceeds_eur)),
        method=lot.method,
        result=money(float(lot.gain_eur), signed=True),
        result_class=tone,
    )
