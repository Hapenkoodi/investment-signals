"""Deterministic Finnish tax rules, including the worked example from vero.fi."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from fi_tax import NOT_TAX_ADVICE, calculate_taxes, load_transactions, render_tax_report
from fi_tax.engine import allocate_money, equity_savings_split, held_at_least
from fi_tax.errors import TaxInputError
from fi_tax.models import Transaction
from fi_tax.rates import RATES_2026, capital_income_tax

ROOT = Path(__file__).resolve().parents[1]


def _row(**overrides: object) -> Transaction:
    payload: dict[str, object] = {
        "trade_date": date(2024, 1, 1),
        "account": "arvo-osuustili",
        "ticker": "AAA",
        "action": "buy",
        "quantity": Decimal("1"),
        "unit_price": Decimal("10"),
        "currency": "EUR",
        "fee": Decimal("0"),
        "fx_rate_to_eur": Decimal("1"),
    }
    payload.update(overrides)
    return Transaction.model_validate(payload)


def test_capital_income_brackets() -> None:
    assert capital_income_tax(Decimal("0"), RATES_2026) == Decimal("0.00")
    assert capital_income_tax(Decimal("-5"), RATES_2026) == Decimal("0.00")
    assert capital_income_tax(Decimal("30000"), RATES_2026) == Decimal("9000.00")
    assert capital_income_tax(Decimal("40000"), RATES_2026) == Decimal("12400.00")


def test_deemed_cost_matches_the_tax_administration_example() -> None:
    # Arvopaperien luovutusten verotus, example in section 4.2.2:
    # sale price 2,500, actual cost 679.47 plus selling costs 25.
    # Held at least 10 years, deemed deduction 1,000, gain 1,500.
    # Held under 10 years, actual cost wins and the gain is 1,795.53.
    long = calculate_taxes(
        [
            _row(trade_date=date(2000, 1, 1), unit_price=Decimal("679.47")),
            _row(
                trade_date=date(2016, 1, 1),
                action="sell",
                unit_price=Decimal("2500"),
                fee=Decimal("25"),
            ),
        ]
    )
    assert long.sales[0].slices[0].method == "deemed"
    assert long.sales[0].calculated_gain_eur == Decimal("1500.00")

    short = calculate_taxes(
        [
            _row(trade_date=date(2014, 6, 1), unit_price=Decimal("679.47")),
            _row(
                trade_date=date(2016, 1, 1),
                action="sell",
                unit_price=Decimal("2500"),
                fee=Decimal("25"),
            ),
        ]
    )
    assert short.sales[0].slices[0].method == "actual"
    assert short.sales[0].calculated_gain_eur == Decimal("1795.53")


def test_fifo_uses_the_oldest_lot_inside_one_account() -> None:
    report = calculate_taxes(
        [
            _row(trade_date=date(2024, 1, 1), unit_price=Decimal("10")),
            _row(trade_date=date(2024, 6, 1), unit_price=Decimal("30")),
            _row(trade_date=date(2024, 12, 1), action="sell", unit_price=Decimal("20")),
        ]
    )
    assert report.sales[0].slices[0].acquired_on == date(2024, 1, 1)
    assert report.sales[0].calculated_gain_eur == Decimal("10.00")


def test_fifo_does_not_cross_accounts() -> None:
    report = calculate_taxes(
        [
            _row(account="first", trade_date=date(2020, 1, 1), unit_price=Decimal("1")),
            _row(account="second", trade_date=date(2024, 1, 1), unit_price=Decimal("10")),
            _row(
                account="second",
                trade_date=date(2024, 6, 1),
                action="sell",
                unit_price=Decimal("10"),
            ),
        ]
    )
    assert report.sales[0].slices[0].acquired_on == date(2024, 1, 1)
    assert report.sales[0].calculated_gain_eur == Decimal("0.00")


def test_not_enough_shares() -> None:
    with pytest.raises(TaxInputError, match="not enough shares"):
        calculate_taxes(
            [
                _row(quantity=Decimal("1")),
                _row(action="sell", quantity=Decimal("2"), unit_price=Decimal("10")),
            ]
        )


def test_ten_year_anniversary_including_leap_day() -> None:
    assert held_at_least(date(2016, 3, 1), date(2026, 3, 1), 10)
    assert not held_at_least(date(2016, 3, 1), date(2026, 2, 28), 10)
    assert held_at_least(date(2016, 2, 29), date(2026, 2, 28), 10)
    assert not held_at_least(date(2016, 2, 29), date(2026, 2, 27), 10)


def test_allocate_money_gives_the_residual_to_the_last_slice() -> None:
    assert allocate_money(Decimal("10"), [Decimal("1"), Decimal("1"), Decimal("1")]) == [
        Decimal("3.33"),
        Decimal("3.33"),
        Decimal("3.34"),
    ]


def test_small_disposal_exemption_does_not_cancel_a_deductible_loss() -> None:
    # Selling prices total 900, so the gain is exempt. Acquisition costs total
    # 1,050, so the loss stays deductible and is not netted against the exempt gain.
    report = calculate_taxes(
        [
            _row(ticker="GAIN", trade_date=date(2024, 1, 1), unit_price=Decimal("200")),
            _row(ticker="LOSS", trade_date=date(2024, 1, 1), unit_price=Decimal("850")),
            _row(
                ticker="GAIN",
                trade_date=date(2024, 6, 1),
                action="sell",
                unit_price=Decimal("400"),
            ),
            _row(
                ticker="LOSS",
                trade_date=date(2024, 6, 1),
                action="sell",
                unit_price=Decimal("500"),
            ),
        ]
    )
    year = report.years[0]
    assert year.small_disposal_exemption
    assert not year.losses_nondeductible
    assert year.taxable_capital_income_eur == Decimal("0.00")
    assert year.remaining_losses[0].amount_eur == Decimal("350.00")


def test_losses_from_2016_offset_dividends_and_expire_after_five_following_years() -> None:
    # Notionals stay above the 1,000 euro disposal rule so the loss is real.
    # A 2020 loss of 3,000 can be used through 2025, not in 2026.
    # A 2021 loss can still absorb the 2026 gain of 2,000.
    expired = calculate_taxes(
        [
            _row(trade_date=date(2020, 1, 1), unit_price=Decimal("5000")),
            _row(trade_date=date(2020, 6, 1), action="sell", unit_price=Decimal("2000")),
            _row(ticker="BBB", trade_date=date(2026, 1, 1), unit_price=Decimal("1000")),
            _row(
                ticker="BBB",
                trade_date=date(2026, 6, 1),
                action="sell",
                unit_price=Decimal("3000"),
            ),
        ]
    )
    year_2026 = expired.years[-1]
    assert year_2026.year == 2026
    assert year_2026.taxable_capital_income_eur == Decimal("2000.00")
    assert year_2026.tax_after_credit_eur == Decimal("600.00")

    usable = calculate_taxes(
        [
            _row(trade_date=date(2021, 1, 1), unit_price=Decimal("5000")),
            _row(trade_date=date(2021, 6, 1), action="sell", unit_price=Decimal("2000")),
            _row(ticker="BBB", trade_date=date(2026, 1, 1), unit_price=Decimal("1000")),
            _row(
                ticker="BBB",
                trade_date=date(2026, 6, 1),
                action="sell",
                unit_price=Decimal("3000"),
            ),
        ]
    )
    latest = usable.years[-1]
    assert latest.taxable_capital_income_eur == Decimal("0.00")
    assert latest.remaining_losses[0].origin_year == 2021
    assert latest.remaining_losses[0].amount_eur == Decimal("1000.00")


def test_pre_2016_loss_does_not_offset_a_dividend() -> None:
    report = calculate_taxes(
        [
            _row(trade_date=date(2015, 1, 1), unit_price=Decimal("5000")),
            _row(trade_date=date(2015, 6, 1), action="sell", unit_price=Decimal("2000")),
            _row(
                trade_date=date(2016, 4, 1),
                action="dividend",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("100"),
            ),
        ]
    )
    year = next(item for item in report.years if item.year == 2016)
    assert year.taxable_capital_income_eur == Decimal("85.00")
    assert year.tax_after_credit_eur == Decimal("25.50")
    assert year.remaining_losses[0].origin_year == 2015
    assert year.remaining_losses[0].amount_eur == Decimal("3000.00")


def test_listed_dividend_is_85_percent_taxable_and_withholding_is_capped() -> None:
    report = calculate_taxes(
        [
            _row(
                trade_date=date(2026, 5, 1),
                action="dividend",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("20"),
                currency="USD",
                fx_rate_to_eur=Decimal("0.90"),
                withholding_tax=Decimal("3"),
            )
        ]
    )
    dividend = report.dividends[0]
    assert dividend.gross_eur == Decimal("18.00")
    assert dividend.taxable_eur == Decimal("15.30")
    assert dividend.withholding_eur == Decimal("2.70")
    assert report.years[0].foreign_tax_credit_eur == Decimal("2.70")
    assert report.years[0].tax_after_credit_eur == Decimal("1.89")


def test_both_small_limits_make_the_loss_nondeductible() -> None:
    report = calculate_taxes(
        [
            _row(unit_price=Decimal("100")),
            _row(action="sell", unit_price=Decimal("40")),
        ]
    )
    year = report.years[0]
    assert year.small_disposal_exemption
    assert year.losses_nondeductible
    assert year.remaining_losses == []
    assert year.taxable_capital_income_eur == Decimal("0.00")


def test_unlisted_dividend_is_left_for_a_later_version(tmp_path: Path) -> None:
    with pytest.raises(TaxInputError, match="unlisted"):
        load_transactions(_write_unlisted(tmp_path))


def test_equity_savings_withdrawal_and_internal_sale() -> None:
    taxable, capital = equity_savings_split(Decimal("500"), Decimal("8000"), Decimal("6000"))
    assert taxable == Decimal("125.00")
    assert capital == Decimal("375.00")
    underwater, returned = equity_savings_split(Decimal("100"), Decimal("900"), Decimal("1000"))
    assert underwater == Decimal("0.00")
    assert returned == Decimal("100.00")

    report = calculate_taxes(
        [
            _row(
                account="osakesaastotili",
                trade_date=date(2024, 1, 1),
                unit_price=Decimal("10"),
            ),
            _row(
                account="osakesaastotili",
                trade_date=date(2026, 1, 1),
                action="sell",
                unit_price=Decimal("100"),
            ),
            _row(
                account="osakesäästötili",
                trade_date=date(2026, 6, 1),
                action="osa_withdrawal",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("8000"),
                account_value_eur=Decimal("8000"),
                net_deposits_eur=Decimal("6000"),
            ),
        ]
    )
    assert report.sales[0].calculated_gain_eur == Decimal("0.00")
    assert report.sales[0].inside_equity_savings_account
    assert report.withdrawals[0].taxable_eur == Decimal("2000.00")
    assert report.years[0].taxable_withdrawals_eur == Decimal("2000.00")


def _closure(**overrides: object) -> Transaction:
    payload: dict[str, object] = {
        "trade_date": date(2026, 12, 1),
        "account": "osakesaastotili",
        "ticker": "OSA",
        "action": "osa_closure",
        "quantity": Decimal("0"),
        "gross_amount": Decimal("800"),
        "currency": "EUR",
        "fee": Decimal("0"),
        "fx_rate_to_eur": Decimal("1"),
        "account_value_eur": Decimal("800"),
        "net_deposits_eur": Decimal("1000"),
    }
    payload.update(overrides)
    return Transaction.model_validate(payload)


def test_equity_savings_closure_loss_is_outside_the_small_sales_rule() -> None:
    # Value 800, deposits 1,000, withdraw all 800. The 200 that is not returned
    # is the deductible loss. TVL 50 § 4 and the equity-savings guidance, section 6.4.
    # A tiny share sale in the same year does not block that loss.
    report = calculate_taxes(
        [
            _row(trade_date=date(2026, 1, 1), unit_price=Decimal("40")),
            _row(trade_date=date(2026, 6, 1), action="sell", unit_price=Decimal("30")),
            _closure(),
        ]
    )
    closure = report.closures[0]
    assert closure.taxable_eur == Decimal("0.00")
    assert closure.capital_eur == Decimal("800.00")
    assert closure.deductible_loss_eur == Decimal("200.00")
    year = report.years[0]
    assert year.closure_loss_eur == Decimal("200.00")
    assert year.losses_nondeductible
    assert year.taxable_capital_income_eur == Decimal("0.00")
    assert year.remaining_losses[0].amount_eur == Decimal("200.00")
    text = render_tax_report(report)
    assert "outside the 1,000 euro disposal rule" in text


def test_equity_savings_closure_at_a_profit_has_no_loss() -> None:
    report = calculate_taxes(
        [
            _closure(
                gross_amount=Decimal("8000"),
                account_value_eur=Decimal("8000"),
                net_deposits_eur=Decimal("6000"),
            )
        ]
    )
    assert report.closures[0].taxable_eur == Decimal("2000.00")
    assert report.closures[0].deductible_loss_eur == Decimal("0.00")
    assert report.years[0].taxable_capital_income_eur == Decimal("2000.00")
    assert report.years[0].tax_after_credit_eur == Decimal("600.00")


def test_equity_savings_closure_rejects_securities_left_behind() -> None:
    with pytest.raises(TaxInputError, match="entire cash value"):
        calculate_taxes(
            [
                _closure(
                    gross_amount=Decimal("100"),
                    account_value_eur=Decimal("800"),
                    net_deposits_eur=Decimal("1000"),
                )
            ]
        )


def test_fund_and_etf_distributions_are_fully_taxable() -> None:
    report = calculate_taxes(
        [
            _row(
                trade_date=date(2026, 6, 1),
                action="dividend",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("100"),
                instrument="fund",
            ),
            _row(
                trade_date=date(2026, 6, 2),
                ticker="NORD.ETF",
                action="dividend",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("40"),
                instrument="etf",
            ),
        ]
    )
    assert [item.taxable_eur for item in report.dividends] == [
        Decimal("100.00"),
        Decimal("40.00"),
    ]


def test_a_fund_sale_uses_the_deemed_acquisition_cost() -> None:
    report = calculate_taxes(
        [
            _row(
                trade_date=date(2010, 1, 15),
                ticker="POHJOINEN",
                quantity=Decimal("100"),
                unit_price=Decimal("0.40"),
                fee=Decimal("1"),
                instrument="fund",
            ),
            _row(
                trade_date=date(2026, 11, 20),
                ticker="POHJOINEN",
                action="sell",
                quantity=Decimal("100"),
                unit_price=Decimal("5"),
                fee=Decimal("0"),
                instrument="fund",
            ),
        ]
    )
    sale = report.sales[0]
    assert sale.slices[0].method == "deemed"
    assert sale.slices[0].deemed_deduction_eur == Decimal("200.00")
    assert sale.calculated_gain_eur == Decimal("300.00")


def test_an_etf_on_an_equity_savings_account_is_warned_and_not_taxed_now() -> None:
    report = calculate_taxes(
        [
            _row(
                account="osakesaastotili",
                ticker="BAD.ETF",
                action="dividend",
                quantity=Decimal("0"),
                unit_price=None,
                gross_amount=Decimal("10"),
                instrument="etf",
            )
        ]
    )
    assert report.dividends[0].taxable_eur == Decimal("0.00")
    assert report.account_warnings
    assert "BAD.ETF" in report.account_warnings[0]
    assert "listed shares" in report.account_warnings[0]


def test_example_transactions_file() -> None:
    report = calculate_taxes(load_transactions(ROOT / "examples" / "transactions.csv"))
    pohjola = next(sale for sale in report.sales if sale.ticker == "PTEL.EX")
    atlas = next(sale for sale in report.sales if sale.ticker == "ATLS.EX")
    assert [slice_.method for slice_ in pohjola.slices] == ["deemed", "actual"]
    assert [slice_.gain_eur for slice_ in pohjola.slices] == [Decimal("300.00"), Decimal("16.00")]
    assert atlas.calculated_gain_eur == Decimal("-246.82")
    assert report.dividends[0].taxable_eur == Decimal("85.00")
    atlas_dividend = next(item for item in report.dividends if item.ticker == "ATLS.EX")
    assert atlas_dividend.taxable_eur == Decimal("15.30")
    etf_dividend = next(item for item in report.dividends if item.ticker == "NORD.ETF")
    assert etf_dividend.taxable_eur == Decimal("40.00")
    assert report.withdrawals[0].taxable_eur == Decimal("125.00")
    year = report.years[-1]
    assert year.year == 2026
    assert year.taxable_capital_income_eur == Decimal("359.48")
    assert year.tax_before_credit_eur == Decimal("107.84")
    assert year.foreign_tax_credit_eur == Decimal("2.70")
    assert year.tax_after_credit_eur == Decimal("105.14")
    text = render_tax_report(report)
    assert NOT_TAX_ADVICE in text
    assert "300.00" in text
    assert "105.14" in text


def _write_unlisted(directory: Path) -> Path:
    path = directory / "unlisted.csv"
    path.write_text(
        "trade_date,account,ticker,action,quantity,unit_price,gross_amount,currency,"
        "fee,fx_rate_to_eur,withholding_tax,account_value_eur,net_deposits_eur,notes,listed\n"
        "2026-01-01,arvo-osuustili,PRIV,dividend,0,,10,EUR,0,1,0,,,,false\n",
        encoding="utf-8",
    )
    return path


def test_a_header_without_trades_is_an_empty_year(tmp_path: Path) -> None:
    header = (ROOT / "examples" / "transactions.csv").read_text(encoding="utf-8").splitlines()[0]
    path = tmp_path / "transactions.csv"
    path.write_text(header + "\n", encoding="utf-8")
    assert load_transactions(path) == []
    report = calculate_taxes([])
    assert report.sales == []
    assert report.years == []
