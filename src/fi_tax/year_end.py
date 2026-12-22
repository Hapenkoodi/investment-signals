"""One tax year's disposals, for the year-end page and the sale simulator.

Every figure is taken from a ``TaxReport`` that ``calculate_taxes`` already
built. This module does not run a second set of tax rules. ``simulate.py``
adds a hypothetical sale to the transactions, calls ``calculate_taxes``, and
passes that report here.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fi_tax.engine import small_sales_headroom
from fi_tax.models import LossCarry, SaleSlice, TaxReport
from fi_tax.rates import NOT_TAX_ADVICE, RATES_2026, CapitalIncomeRates

# Form 9A, tax year 2026 record description (tietuekuvaus), 22 September 2026:
# https://www.vero.fi/contentassets/c6b01d0d1b71480eae0e06e07031af21/verohallinto_tietuekuvaus_2026_9a.pdf
# English filling instructions:
# https://www.vero.fi/en/About-us/contact-us/forms/filling-instructions/9a-capital-gains-and-capital-losses-from-trading-with-securities---instructions/
FORM_9A_SOURCE = (
    "Field names follow the Tax Administration's 2026 record description for "
    "form 9A (tietuekuvaus, 22 September 2026) and the English filling "
    "instructions. This file is a comparison sheet. It is not a file you can "
    "upload to MyTax, and it does not include a name or an identity code. "
    "Acquisition expenses are not split out from the acquisition price. "
    "Equity-savings-account sales are omitted because they are not taxed as "
    "disposals. Totals cover only the trades in this file, not amounts "
    "already on a pre-completed return. The 1,000 euro rule is not a 9A "
    "field; the form still asks for every transfer."
)


@dataclass(frozen=True)
class DisposalLot:
    """One FIFO slice of a taxable disposal. ``gain_eur`` is signed."""

    ticker: str
    quantity: Decimal
    sold_on: date
    acquired_on: date
    proceeds_eur: Decimal
    selling_costs_eur: Decimal
    acquisition_cost_eur: Decimal
    deemed_deduction_eur: Decimal
    method: str
    gain_eur: Decimal


@dataclass(frozen=True)
class YearEnd:
    """The year-end figures a page or the sale simulator can show."""

    year: int
    proceeds_eur: Decimal
    calculated_gains_eur: Decimal
    calculated_losses_eur: Decimal
    taxable_gains_after_rule_eur: Decimal
    deductible_losses_after_rule_eur: Decimal
    small_disposal_exemption: bool
    losses_nondeductible: bool
    headroom_eur: Decimal
    loss_used_eur: Decimal
    remaining_losses: tuple[LossCarry, ...]
    lots: tuple[DisposalLot, ...]
    has_year: bool


def build_year_end(
    report: TaxReport | None,
    year: int,
    rates: CapitalIncomeRates = RATES_2026,
) -> YearEnd:
    """Read one calendar year out of a finished tax report."""

    year_result = None
    if report is not None:
        year_result = next((item for item in report.years if item.year == year), None)
    lots = _lots(report, year)
    remaining = _remaining(report, year, rates)
    proceeds = year_result.disposal_proceeds_eur if year_result else Decimal("0.00")
    gains = year_result.calculated_gains_eur if year_result else Decimal("0.00")
    losses = year_result.calculated_losses_eur if year_result else Decimal("0.00")
    exempt = bool(year_result and year_result.small_disposal_exemption)
    blocked = bool(year_result and year_result.losses_nondeductible)
    return YearEnd(
        year=year,
        proceeds_eur=proceeds,
        calculated_gains_eur=gains,
        calculated_losses_eur=losses,
        taxable_gains_after_rule_eur=Decimal("0.00") if exempt else gains,
        deductible_losses_after_rule_eur=Decimal("0.00") if blocked else losses,
        small_disposal_exemption=exempt,
        losses_nondeductible=blocked,
        headroom_eur=small_sales_headroom(proceeds, rates),
        loss_used_eur=year_result.loss_used_eur if year_result else Decimal("0.00"),
        remaining_losses=remaining,
        lots=lots,
        has_year=year_result is not None,
    )


def available_years(report: TaxReport | None, *, today: date) -> tuple[int, ...]:
    """Years the report contains, always including the calendar year."""

    found = {item.year for item in report.years} if report is not None else set()
    found.add(today.year)
    return tuple(sorted(found, reverse=True))


def form_9a_csv(year_end: YearEnd) -> str:
    """A CSV whose columns use the official 9A names.

    Summary rows use record ids 942, 943 and 944. Each lot is one item row
    with ids 160, 161, 162, 164, 163, 167, 165, 166, 168, 930 and 931.
    """

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["section", "field_id", "name_fi", "name_en", "value"])
    writer.writerow(["note", "", "Huomio", "Note", FORM_9A_SOURCE])
    writer.writerow(["note", "", NOT_TAX_ADVICE, NOT_TAX_ADVICE, ""])
    writer.writerow(
        [
            "summary",
            "942",
            "Arvopapereiden myyntihinnat yhteensä",
            "Total selling prices",
            _money(year_end.proceeds_eur),
        ]
    )
    writer.writerow(
        [
            "summary",
            "943",
            "Arvopapereiden luovutusvoitot yhteensä",
            "Total capital gains",
            _money(year_end.calculated_gains_eur),
        ]
    )
    writer.writerow(
        [
            "summary",
            "944",
            "Arvopapereiden luovutustappiot yhteensä",
            "Total capital losses",
            _money(year_end.calculated_losses_eur),
        ]
    )
    for lot in year_end.lots:
        gain, loss = _gain_and_loss(lot.gain_eur)
        writer.writerow(["item", "160", "Arvopaperin nimi", "Name of security", lot.ticker])
        writer.writerow(["item", "161", "Kappalemäärä", "Quantity", quantity_text(lot.quantity)])
        writer.writerow(["item", "162", "Luovutuspäivä", "Selling date", lot.sold_on.isoformat()])
        writer.writerow(
            ["item", "164", "Hankintapäivä", "Acquisition date", lot.acquired_on.isoformat()]
        )
        writer.writerow(["item", "163", "Luovutushinta", "Selling price", _money(lot.proceeds_eur)])
        writer.writerow(
            ["item", "167", "Myyntikulut", "Selling expenses", _money(lot.selling_costs_eur)]
        )
        writer.writerow(
            [
                "item",
                "165",
                "Hankintahinta",
                "Acquisition price",
                _money(lot.acquisition_cost_eur),
            ]
        )
        writer.writerow(
            [
                "item",
                "166",
                "Hankintakulut",
                "Acquisition expenses",
                "0.00",
            ]
        )
        writer.writerow(
            [
                "item",
                "168",
                "Hankintameno-olettama",
                "Deemed acquisition cost",
                _money(lot.deemed_deduction_eur) if lot.method == "deemed" else "",
            ]
        )
        writer.writerow(["item", "930", "Luovutusvoitto", "Capital gain", _money(gain)])
        writer.writerow(["item", "931", "Luovutustappio", "Capital loss", _money(loss)])
    return buffer.getvalue()


def _remaining(
    report: TaxReport | None,
    year: int,
    rates: CapitalIncomeRates,
) -> tuple[LossCarry, ...]:
    """Losses still available at the end of ``year``, including quiet years."""

    if report is None:
        return ()
    prior = [item for item in report.years if item.year <= year]
    if not prior:
        return ()
    latest = prior[-1]
    carries = latest.remaining_losses
    if latest.year == year:
        return tuple(item for item in carries if item.amount_eur > 0)
    alive = [
        item
        for item in carries
        if year <= item.origin_year + rates.loss_carryforward_years and item.amount_eur > 0
    ]
    return tuple(alive)


def _lots(report: TaxReport | None, year: int) -> tuple[DisposalLot, ...]:
    if report is None:
        return ()
    rows: list[DisposalLot] = []
    for sale in report.sales:
        if sale.sold_on.year != year or sale.inside_equity_savings_account:
            continue
        for slice_ in sale.slices:
            rows.append(_lot(slice_))
    rows.sort(key=lambda item: (item.sold_on, item.ticker, item.acquired_on))
    return tuple(rows)


def _lot(slice_: SaleSlice) -> DisposalLot:
    return DisposalLot(
        ticker=slice_.ticker,
        quantity=slice_.quantity,
        sold_on=slice_.sold_on,
        acquired_on=slice_.acquired_on,
        proceeds_eur=slice_.proceeds_eur,
        selling_costs_eur=slice_.selling_costs_eur,
        acquisition_cost_eur=slice_.acquisition_cost_eur,
        deemed_deduction_eur=slice_.deemed_deduction_eur,
        method=slice_.method,
        gain_eur=slice_.gain_eur,
    )


def _gain_and_loss(gain: Decimal) -> tuple[Decimal, Decimal]:
    if gain > 0:
        return gain, Decimal("0.00")
    if gain < 0:
        return Decimal("0.00"), -gain
    return Decimal("0.00"), Decimal("0.00")


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def quantity_text(value: Decimal) -> str:
    """``100`` stays ``100`` and ``2.500`` becomes ``2.5``."""

    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
