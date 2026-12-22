"""Deterministic Finnish investment-tax calculations.

The model is not involved. Every figure in this package comes from the rules
implemented in code. This is not tax advice. Confirm the result with
vero.fi or a tax advisor before filing.

The library calculates capital gains with FIFO and the deemed acquisition
cost (hankintameno-olettama), the small-disposal exemption and the paired
loss rule, loss carryforward, the 85 percent taxable share of listed
dividends, a capped foreign withholding credit, the taxable share of an
equity savings account (osakesäästötili) withdrawal, and the deductible loss
when that account is closed. ``simulate_sale`` answers what one more sale
would do to a year, without recording it, and ``suggest_sales`` looks for
sales that would lower the tax.
"""

from fi_tax.engine import calculate_taxes, small_sales_headroom
from fi_tax.io import load_transactions, render_tax_report
from fi_tax.rates import NOT_TAX_ADVICE, RATES_2026, CapitalIncomeRates
from fi_tax.simulate import simulate_sale
from fi_tax.suggest import suggest_sales

__all__ = [
    "NOT_TAX_ADVICE",
    "RATES_2026",
    "CapitalIncomeRates",
    "calculate_taxes",
    "load_transactions",
    "render_tax_report",
    "simulate_sale",
    "small_sales_headroom",
    "suggest_sales",
]
