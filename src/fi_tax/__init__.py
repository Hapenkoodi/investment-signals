"""Deterministic Finnish investment-tax calculations.

The model is not involved. Every figure in this package comes from the rules
implemented in code. This is not tax advice. Confirm the result with
vero.fi or a tax advisor before filing.

v0.1 implements capital gains with FIFO and the deemed acquisition cost
(hankintameno-olettama), the small-disposal exemption, loss carryforward,
the 85 percent taxable share of listed dividends, a capped foreign
withholding credit, and the taxable share of an equity savings account
(osakesäästötili) withdrawal.
"""

from fi_tax.engine import calculate_taxes
from fi_tax.io import load_transactions, render_tax_report
from fi_tax.rates import NOT_TAX_ADVICE, RATES_2026, CapitalIncomeRates

__all__ = [
    "NOT_TAX_ADVICE",
    "RATES_2026",
    "CapitalIncomeRates",
    "calculate_taxes",
    "load_transactions",
    "render_tax_report",
]
