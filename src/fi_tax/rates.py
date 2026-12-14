"""Capital-income parameters for a private individual.

The defaults follow the Finnish Tax Administration's public guidance for tax
year 2026. They are a software default, not a filing position.

Sources, all on vero.fi:

- Capital income 30 percent up to 30,000 euros and 34 percent above:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/maksa-vero-sijoituksista/
- Selling shares, including the deemed acquisition cost and the 1,000 euro rule:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakkeiden_myynt/
  https://www.vero.fi/en/individuals/property/investments/selling-shares/
- Detailed disposal guidance (FIFO, losses, deemed cost worked examples):
  https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/
- Listed dividends, 85 percent taxable:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/listatusta-yhti%C3%B6st%C3%A4-saadut-osingot/
- Foreign dividends:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/ulkomailta-saadut-osingot/
- Equity savings account (osakesäästötili), including the ban on fund units and ETFs:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakes%C3%A4%C3%A4st%C3%B6tili/
  https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/
- Fund profit shares are capital income, and a sale of fund units is a capital gain:
  https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/sijoitusrahastoosuude/
- A listed ETF distribution is capital income, not a dividend (KHO 2021:90):
  https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/47901/osinkotulojen-verotus6/
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

NOT_TAX_ADVICE = (
    "Not tax advice. fi_tax is a deterministic sketch of selected Finnish "
    "investment-tax rules for tests and personal bookkeeping. Confirm every "
    "figure with vero.fi or a tax advisor before you file."
)


def money(value: Decimal) -> Decimal:
    """Round a euro amount to the nearest cent, half away from zero."""

    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CapitalIncomeRates:
    """Rates for one tax year. Replace the default when the law changes."""

    tax_year: int
    basic_rate: Decimal
    basic_bracket_limit_eur: Decimal
    surtax_rate: Decimal
    deemed_cost_short: Decimal
    deemed_cost_long: Decimal
    long_holding_years: int
    small_disposal_limit_eur: Decimal
    listed_dividend_taxable_fraction: Decimal
    # A loss may be used in the loss year and this many following years.
    loss_carryforward_years: int
    # Losses that arose in this year or later may offset other capital income,
    # not only capital gains. Earlier losses stay gains-only.
    other_income_loss_from_year: int


# Confirm against vero.fi for the year you file. The bracket and the 85/15
# dividend split have been stable; the library still does not track mid-year
# law changes.
RATES_2026 = CapitalIncomeRates(
    tax_year=2026,
    basic_rate=Decimal("0.30"),
    basic_bracket_limit_eur=Decimal("30000"),
    surtax_rate=Decimal("0.34"),
    deemed_cost_short=Decimal("0.20"),
    deemed_cost_long=Decimal("0.40"),
    long_holding_years=10,
    small_disposal_limit_eur=Decimal("1000"),
    listed_dividend_taxable_fraction=Decimal("0.85"),
    loss_carryforward_years=5,
    other_income_loss_from_year=2016,
)


def capital_income_tax(amount: Decimal, rates: CapitalIncomeRates) -> Decimal:
    """Tax on a positive capital-income amount, in euros.

    Other capital income you received outside this file can push you into the
    upper bracket. Pass that combined income in if you need the bracket to be
    right. A negative amount is not a refund; the tax is zero.
    """

    if amount <= 0:
        return Decimal("0.00")
    basic = min(amount, rates.basic_bracket_limit_eur)
    extra = amount - basic
    return money(basic * rates.basic_rate + extra * rates.surtax_rate)
