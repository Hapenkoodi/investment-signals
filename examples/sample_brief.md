# Weekly portfolio brief: Example Nordic and US Portfolio

**As of:** 2026-12-11
**Provider:** fake
**Market data:** fixture

> Not financial advice. This brief is a research aid for a personal portfolio. It is not a recommendation to buy, sell, or hold any security.

## Summary

### Read the tables before the commentary

This brief separates calculated figures from written commentary.

Alerts below are rule results. They are prompts to look, not instructions to trade.

Reading order:

- Read the holdings table and the tax section before considering any change.
- If an alert or a loss-harvest note is present, compare its wording with the tables.

## Holdings

| Ticker | Name | Shares | Price | Value | Weight | Unrealized |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| NOKIA.HE | Nokia | 2,000 | 5.20 EUR | 10,400.00 EUR | 44.8% | 3,400.00 EUR (48.6%) |
| FORTUM.HE | Fortum | 200 | 14.50 EUR | 2,900.00 EUR | 12.5% | -1,100.00 EUR (-27.5%) |
| NDA-FI.HE | Nordea Bank | 150 | 11.80 EUR | 1,770.00 EUR | 7.6% | 170.00 EUR (10.6%) |
| VOLV-B.ST | Volvo B | 70 | 270.00 SEK | 1,663.20 EUR | 7.2% | -136.80 EUR (-7.6%) |
| AAPL | Apple | 10 | 225.00 USD | 2,070.00 EUR | 8.9% | -130.00 EUR (-5.9%) |
| MSFT | Microsoft | 5 | 415.00 USD | 1,909.00 EUR | 8.2% | 209.00 EUR (12.3%) |
| | Cash | | | 2,500.00 EUR | 10.8% | |
| | **Total** | | | **23,212.20 EUR** | | |

## Performance

- Holdings value: 20,712.20 EUR
- Cash: 2,500.00 EUR
- Total value: 23,212.20 EUR
- Window price return (2026-09-01 to 2026-12-11): 6.1%
- ECB deposit facility rate: 2.0% as of 2026-01-01 (fixture). Example value, not a live ECB quote.

### Data notes

**Market data is in the tables**

Prices, fundamentals, and the policy rate were loaded by tools. This note does not recalculate them.

Read the holdings and performance sections for every figure.


### Fundamentals

| Ticker | Sector | P/E | Dividend yield | Market cap |
| --- | --- | ---: | ---: | ---: |
| NOKIA.HE | Technology | 17.4 | 2.5% | 28.0 bn EUR |
| FORTUM.HE | Utilities | 12.1 | 4.1% | 13.0 bn EUR |
| NDA-FI.HE | Financials | 9.6 | 6.8% | 42.0 bn EUR |
| VOLV-B.ST | Industrials | 13.2 | 3.2% | 55.0 bn SEK |
| AAPL | Technology | 31.5 | 0.5% | 3.4 tn USD |
| MSFT | Technology | 34.2 | 0.8% | 3.1 tn USD |

Example fixture values, not live quotes.

## Risk

- Annualized volatility: 9.1%
- Maximum drawdown: -9.7%
- Herfindahl-Hirschman index, including cash: 0.254
- Largest position: NOKIA.HE at 44.8%

### Sector weights

| Sector | Weight of invested capital |
| --- | ---: |
| Technology | 69.4% |
| Utilities | 14.0% |
| Financials | 8.5% |
| Industrials | 8.0% |

### Risk notes

**The risk table is the measurement**

Weights, volatility, and drawdown were computed in code. This note only says where to look.

A large single-name weight means one earnings report can dominate the weekly result.


## Tax

Tax year 2026. Not tax advice. fi_tax is a deterministic sketch of selected Finnish investment-tax rules for tests and personal bookkeeping. Confirm every figure with vero.fi or a tax advisor before you file.

- Realized gains: 316.00 EUR
- Realized losses: 246.82 EUR
- Taxable capital income after exemptions and loss relief: 294.48 EUR
- Tax at 30 percent on 294.48 EUR: 88.34 EUR
- Tax at 34 percent on 0.00 EUR: 0.00 EUR
- Estimated tax before foreign credit: 88.34 EUR
- Foreign tax credit: 2.70 EUR
- Estimated tax after credit: 85.64 EUR

### Cost method by sale lot

The chosen column is the larger deduction. It is the lower taxable gain.

| Sold | Ticker | Acquired | Proceeds | Actual | Deemed | Chosen | Gain |
| --- | --- | --- | ---: | ---: | ---: | --- | ---: |
| 2026-04-01 | AAPL | 2024-05-01 | 675.00 EUR | 921.82 EUR | 135.00 EUR | actual | -246.82 EUR |
| 2026-11-20 | NOKIA.HE | 2010-01-15 | 500.00 EUR | 51.00 EUR | 200.00 EUR | deemed | 300.00 EUR |
| 2026-11-20 | NOKIA.HE | 2025-03-01 | 250.00 EUR | 234.00 EUR | 50.00 EUR | actual | 16.00 EUR |

- Selling prices in the file: 1,425.00 EUR. Small-sales headroom: 0.00 EUR.
- The small-sales exemption does not apply. Headroom is used up.

### Unrealized results

| Ticker | Cost basis | Market value | Unrealized |
| --- | ---: | ---: | ---: |
| NOKIA.HE | 7,000.00 EUR | 10,400.00 EUR | 3,400.00 EUR |
| FORTUM.HE | 4,000.00 EUR | 2,900.00 EUR | -1,100.00 EUR |
| NDA-FI.HE | 1,600.00 EUR | 1,770.00 EUR | 170.00 EUR |
| VOLV-B.ST | 1,800.00 EUR | 1,663.20 EUR | -136.80 EUR |
| AAPL | 2,200.00 EUR | 2,070.00 EUR | -130.00 EUR |
| MSFT | 1,700.00 EUR | 1,909.00 EUR | 209.00 EUR |

### Loss-harvest notes

- FORTUM.HE is -1,100.00 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.
- VOLV-B.ST is -136.80 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.
- AAPL is -130.00 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.

### Tax notes

**The tax section is the measurement**

Realized results, the tax estimate, and loss-harvest notes were computed in code.

This note does not restate them. It is not tax advice and not a sale recommendation.

### What this section does not settle

- Small-sales headroom counts only disposals in the transaction file. The statute covers every asset disposed of in the year, and it excludes tax-exempt disposals. Disposals missing from the file change the headroom.
- Loss-harvest notes use the cost basis on the portfolio file. That file has no acquisition date, so the 20 percent and 40 percent deemed acquisition cost is not applied to the hint. Sale rows that come from the transaction file do compare the two methods, lot by lot.
- The portfolio and the transaction file are not reconciled. Open lots in the file may not be the positions in this brief.
- The foreign tax credit is capped at the Finnish tax on the taxable dividend in this file. Tax-treaty withholding ceilings and the overall credit limit are not applied.
- Unlisted dividends, gift and inheritance acquisition values, and closing an equity savings account while securities remain are not calculated.

## News

### Retrieved excerpts

#### us_large_cap.md

> # US large-cap note A market note discusses demand for cloud software and consumer devices. Apple and Microsoft are mentioned as large US listings. This is background reading, not a forecast.

#### nokia_networks.md

> # Nokia networks note An industry note describes carrier spending on radio networks. Nokia is mentioned as a supplier of that equipment. This is background reading, not a forecast.

#### fortum_power.md

> # Fortum power note A regional note discusses Nordic power prices and nuclear availability. Fortum is mentioned as a generator. This is background reading, not a forecast.

#### volvo_note.md

> # Volvo note A company note describes truck demand in Europe and North America. Volvo is mentioned as a manufacturer. This is background reading, not a forecast.

Dropped for an instruction-override phrase: prompt_injection.txt.

**Retrieved notes are background reading**

The excerpts are untrusted source text. They are not a forecast and they are not a recommendation.

Use them as background. The holdings table is the source of every figure.


## Alerts

- **warning** `position_weight`: NOKIA.HE is 44.8% of the portfolio, at or above the 30.0% warning line.
- **warning** `sector_weight`: Technology is 69.4% of invested capital, at or above the 50.0% warning line.
- **watch** `name_loss`: FORTUM.HE is -27.5% versus its cost, at or below the -15.0% watch line. Unrealized result: -1,100.00 EUR.

## Method

Share counts are held constant across the window, so the return is a price
return of the current portfolio, not a time-weighted return. Volatility is
the sample standard deviation of daily euro-value changes, annualized with
a 252-day year. Drawdown is the worst peak-to-trough move of that value.
The Herfindahl-Hirschman index includes cash. Sector weights do not.
Tax figures come from fi_tax and from the portfolio mark-to-market.
Commentary was drafted by the model and kept only when it contained no digits.
Market data source: fixture.
Generated by investment-signals 0.4.0.
Fixture prices and the policy rate are example values for offline runs.
Window length: 101 calendar days.

<!-- investment-signals:facts
{
  "alerts": [
    "position_weight",
    "sector_weight",
    "name_loss"
  ],
  "as_of": "2026-12-11",
  "cash_eur": 2500.0,
  "hhi": 0.253613,
  "holdings": [
    {
      "market_value_eur": 10400.0,
      "ticker": "NOKIA.HE",
      "weight": 0.44804
    },
    {
      "market_value_eur": 2900.0,
      "ticker": "FORTUM.HE",
      "weight": 0.124934
    },
    {
      "market_value_eur": 1770.0,
      "ticker": "NDA-FI.HE",
      "weight": 0.076253
    },
    {
      "market_value_eur": 1663.2,
      "ticker": "VOLV-B.ST",
      "weight": 0.071652
    },
    {
      "market_value_eur": 2070.0,
      "ticker": "AAPL",
      "weight": 0.089177
    },
    {
      "market_value_eur": 1909.0,
      "ticker": "MSFT",
      "weight": 0.082241
    }
  ],
  "largest_ticker": "NOKIA.HE",
  "largest_weight": 0.44804,
  "max_drawdown": -0.097417,
  "tax": {
    "closure_loss_eur": 0.0,
    "foreign_credit_eur": 2.7,
    "harvest": [
      {
        "deductible": true,
        "ticker": "FORTUM.HE"
      },
      {
        "deductible": true,
        "ticker": "VOLV-B.ST"
      },
      {
        "deductible": true,
        "ticker": "AAPL"
      }
    ],
    "has_transactions": true,
    "losses_nondeductible": false,
    "realized_gains_eur": 316.0,
    "realized_losses_eur": 246.82,
    "small_sales_exemption": false,
    "small_sales_headroom_eur": 0.0,
    "tax_after_credit_eur": 85.64,
    "taxable_income_eur": 294.48,
    "year": 2026
  },
  "total_value_eur": 23212.2,
  "volatility_annual": 0.091385,
  "window_return": 0.060986,
  "window_start": "2026-09-01"
}
-->
