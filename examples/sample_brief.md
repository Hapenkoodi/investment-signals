# Weekly portfolio brief: Example Nordic and US Portfolio

**As of:** 2026-12-11
**Provider:** fake
**Market data:** fixture

> Not financial advice. This brief is a research aid for a personal portfolio. It is not a recommendation to buy, sell, or hold any security.

## Summary

### Read the tables before the commentary

This brief separates calculated figures from written commentary.

Sources: [Holdings](#holdings), [Risk](#risk)

Alerts below are rule results. They are prompts to look, not instructions to trade.

Sources: [Alerts](#alerts)

Reading order:

- Read the holdings table and the tax section before considering any change.
- If an alert or a loss-harvest note is present, compare its wording with the tables.

## Alerts

- **warning** `drawdown`: The window drawdown is -30.8%, at or below the -20.0% warning line.
- **warning** `position_weight`: PTEL.EX is 40.8% of the portfolio, at or above the 30.0% warning line.
- **warning** `sector_weight`: Technology is 58.4% of invested capital, at or above the 50.0% warning line.
- **watch** `name_loss`: AURA.EX is -27.5% versus its cost, at or below the -15.0% watch line. Unrealized result: -1,100.00 EUR.
- **watch** `volatility`: Annualized volatility is 21.5%, at or above the 20.0% watch line.

## Holdings

| Ticker | Name | Shares | Price | Value | Weight | Unrealized |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| PTEL.EX | Pohjola Telecom | 2,000 | 5.20 EUR | 10,400.00 EUR | 40.8% | 3,400.00 EUR (48.6%) |
| AURA.EX | Aurora Energia | 200 | 14.50 EUR | 2,900.00 EUR | 11.4% | -1,100.00 EUR (-27.5%) |
| KVAR.EX | Kvarken Bank | 150 | 11.80 EUR | 1,770.00 EUR | 7.0% | 170.00 EUR (10.6%) |
| FJORD-B.EX | Fjord Trucks B | 70 | 270.00 SEK | 1,663.20 EUR | 6.5% | -136.80 EUR (-7.6%) |
| ATLS.EX | Atlas Devices | 10 | 225.00 USD | 2,070.00 EUR | 8.1% | -130.00 EUR (-5.9%) |
| NWBIO.EX | Northwind Bio | 5 | 415.00 USD | 1,909.00 EUR | 7.5% | 209.00 EUR (12.3%) |
| NORD.ETF | Nordic Equity ETF | 20 | 50.00 EUR | 1,000.00 EUR | 3.9% | 100.00 EUR (11.1%) |
| POHJOINEN | Pohjoinen Kasvurahasto | 100 | 12.50 EUR | 1,250.00 EUR | 4.9% | 150.00 EUR (13.6%) |
| | Cash | | | 2,500.00 EUR | 9.8% | |
| | **Total** | | | **25,462.20 EUR** | | |

## Performance

- Holdings value: 22,962.20 EUR
- Cash: 2,500.00 EUR
- Total value: 25,462.20 EUR
- Window price return (2024-12-02 to 2026-12-11): 19.5%
- ECB deposit facility rate: 2.0% as of 2026-01-01 (fixture). Example value, not a live ECB quote.

### Data notes

**Market data is in the tables**

Prices, fundamentals, and the policy rate were loaded by tools. This note does not recalculate them.

Sources: [Holdings](#holdings), [Performance](#performance), [Fundamentals](#fundamentals)

Read the holdings and performance sections for every figure.

Sources: [Holdings](#holdings), [Performance](#performance)


### Fundamentals

| Ticker | Sector | P/E | Dividend yield | Market cap |
| --- | --- | ---: | ---: | ---: |
| PTEL.EX | Technology | 17.4 | 2.5% | 6.2 bn EUR |
| AURA.EX | Utilities | 12.1 | 4.1% | 3.1 bn EUR |
| KVAR.EX | Financials | 9.6 | 6.8% | 9.4 bn EUR |
| FJORD-B.EX | Industrials | 13.2 | 3.2% | 38.0 bn SEK |
| ATLS.EX | Technology | 26.3 | 0.5% | 74.0 bn USD |
| NWBIO.EX | Healthcare |  | 0.0% | 2.3 bn USD |
| NORD.ETF |  |  |  |  |
| POHJOINEN |  |  |  |  |

Example fixture values, not live quotes.

## Risk

- Annualized volatility: 21.5%
- Maximum drawdown: -30.8%
- Herfindahl-Hirschman index, including cash: 0.215
- Largest position: PTEL.EX at 40.8%

### Sector weights

Funds are split into their own sectors when an allocation is known.

| Sector | Weight of invested capital |
| --- | ---: |
| Technology | 58.4% |
| Utilities | 12.6% |
| Healthcare | 10.8% |
| Financials | 9.2% |
| Industrials | 9.0% |

### Country weights

Funds are split by country when an allocation is known. A missing country is Unknown.

| Country | Weight of invested capital |
| --- | ---: |
| Finland | 69.8% |
| United States | 20.6% |
| Sweden | 8.5% |
| Denmark | 1.1% |

### Risk notes

**The risk table is the measurement**

Weights, volatility, and drawdown were computed in code. This note only says where to look.

Sources: [Risk](#risk)

A large single-name weight means one earnings report can dominate the weekly result.

Sources: [Holdings](#holdings), [Risk](#risk)


## Tax

Tax year 2026. Not tax advice. fi_tax is a deterministic sketch of selected Finnish investment-tax rules for tests and personal bookkeeping. Confirm every figure with vero.fi or a tax advisor before you file.

- Realized gains: 316.00 EUR
- Realized losses: 246.82 EUR
- Taxable capital income after exemptions and loss relief: 359.48 EUR
- Tax at 30 percent on 359.48 EUR: 107.84 EUR
- Tax at 34 percent on 0.00 EUR: 0.00 EUR
- Estimated tax before foreign credit: 107.84 EUR
- Foreign tax credit: 2.70 EUR
- Estimated tax after credit: 105.14 EUR

### Cost method by sale lot

The chosen column is the larger deduction. It is the lower taxable gain.

| Sold | Ticker | Acquired | Proceeds | Actual | Deemed | Chosen | Gain |
| --- | --- | --- | ---: | ---: | ---: | --- | ---: |
| 2026-04-01 | ATLS.EX | 2024-05-01 | 675.00 EUR | 921.82 EUR | 135.00 EUR | actual | -246.82 EUR |
| 2026-11-20 | PTEL.EX | 2010-01-15 | 500.00 EUR | 51.00 EUR | 200.00 EUR | deemed | 300.00 EUR |
| 2026-11-20 | PTEL.EX | 2025-03-01 | 250.00 EUR | 234.00 EUR | 50.00 EUR | actual | 16.00 EUR |

- Selling prices in the file: 1,425.00 EUR. Small-sales headroom: 0.00 EUR.
- The small-sales exemption does not apply. Headroom is used up.

### Unrealized results

| Ticker | Cost basis | Market value | Unrealized |
| --- | ---: | ---: | ---: |
| PTEL.EX | 7,000.00 EUR | 10,400.00 EUR | 3,400.00 EUR |
| AURA.EX | 4,000.00 EUR | 2,900.00 EUR | -1,100.00 EUR |
| KVAR.EX | 1,600.00 EUR | 1,770.00 EUR | 170.00 EUR |
| FJORD-B.EX | 1,800.00 EUR | 1,663.20 EUR | -136.80 EUR |
| ATLS.EX | 2,200.00 EUR | 2,070.00 EUR | -130.00 EUR |
| NWBIO.EX | 1,700.00 EUR | 1,909.00 EUR | 209.00 EUR |
| NORD.ETF | 900.00 EUR | 1,000.00 EUR | 100.00 EUR |
| POHJOINEN | 1,100.00 EUR | 1,250.00 EUR | 150.00 EUR |

### Loss-harvest notes

- AURA.EX is -1,100.00 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.
- FJORD-B.EX is -136.80 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.
- ATLS.EX is -130.00 EUR versus the cost basis on the portfolio file. A sale at the latest price would realize that loss on the actual-cost method. The paired small-sales block would not remove it, because selling prices and acquisition costs would not both stay within 1,000.00 EUR. Deemed acquisition cost is not applied: the portfolio file has no acquisition date. This is not a recommendation to sell.

### Tax notes

**The tax section is the measurement**

Realized results, the tax estimate, and loss-harvest notes were computed in code.

Sources: [Tax](#tax)

This note does not restate them. It is not tax advice and not a sale recommendation.

Sources: [Tax](#tax)

### What this section does not settle

- Small-sales headroom counts only disposals in the transaction file. The statute covers every asset disposed of in the year, and it excludes tax-exempt disposals. Disposals missing from the file change the headroom.
- Loss-harvest notes use the cost basis on the portfolio file. That file has no acquisition date, so the 20 percent and 40 percent deemed acquisition cost is not applied to the hint. Sale rows that come from the transaction file, and the sale simulator on the Tax page, do compare the two methods, lot by lot.
- The portfolio and the transaction file are not reconciled. Open lots in the file may not be the positions in this brief.
- The foreign tax credit is capped at the Finnish tax on the taxable dividend in this file. Tax-treaty withholding ceilings and the overall credit limit are not applied.
- Unlisted dividends, gift and inheritance acquisition values, and closing an equity savings account while securities remain are not calculated.
- Fund and ETF profit distributions in this file are taxed in full as capital income. The 85 percent fraction is only for listed-company dividends. The instrument field says which rule applies; the ticker is not interpreted.
- An ETF or fund on an equity savings account is not a permitted holding. A sale or distribution on that account is still treated as an internal event, because the guidance says selling a forbidden holding there has no immediate tax consequence. Closing the account, or treating the purchase as a withdrawal, is not calculated.

## Calendar and releases

### Coming dates, next 90 days

| Date | Ticker | Company | Event | Source |
| --- | --- | --- | --- | --- |
| 2026-12-18 | ATLS.EX | Atlas Devices | Ex-dividend date | Demo data (fictional), 2026-12-11 |
| 2027-01-26 | ATLS.EX | Atlas Devices | Earnings report (estimate) | Demo data (fictional), 2026-12-11 |
| 2027-01-28 | PTEL.EX | Pohjola Telecom | Earnings report | Demo data (fictional), 2026-12-11 |
| 2027-02-02 | KVAR.EX | Kvarken Bank | Earnings report | Demo data (fictional), 2026-12-11 |
| 2027-02-02 | PTEL.EX | Pohjola Telecom | Ex-dividend date | Demo data (fictional), 2026-12-11 |
| 2027-02-04 to 2027-02-08 | AURA.EX | Aurora Energia | Earnings report (estimate) | Demo data (fictional), 2026-12-11 |
| 2027-02-11 | PTEL.EX | Pohjola Telecom | Dividend payment | Demo data (fictional), 2026-12-11 |

No coming date is known for: FJORD-B.EX, NWBIO.EX.

### Releases, last 14 days

| Date | Ticker | Company | Release | Source |
| --- | --- | --- | --- | --- |
| 2026-12-09 | PTEL.EX | Pohjola Telecom | Pohjola Telecom to deliver radio network equipment to a Nordic operator | ptel.example |
| 2026-12-08 | AURA.EX | Aurora Energia | Aurora Energia starts building a wind farm in northern Finland | aura.example |
| 2026-12-01 | PTEL.EX | Pohjola Telecom | Pohjola Telecom publishes its financial calendar for next year | ptel.example |

## News

### Retrieved excerpts

#### aurora_power.md

> Aurora Energia power note A fictional regional note discusses lower Nordic power prices and a delayed plant restart. Aurora Energia is described as a generator whose earnings fell with prices. This is background reading, not a forecast.

#### pohjola_networks.md

> Pohjola Telecom networks note A fictional industry note describes carrier spending on radio networks after a slow year. Pohjola Telecom is described as a supplier that won new contracts in the spring. This is background reading, not a forecast.

#### fjord_note.md

> Fjord Trucks note A fictional company note describes truck orders in Europe and North America, and a price cut to keep volumes. Fjord Trucks is described as a manufacturer with a steady order book. This is background reading, not a forecast.

#### us_growth.md

> US growth note A fictional market note discusses demand for consumer devices and the trial calendar of small biotech companies. Atlas Devices is described as a device maker with steady sales, and Northwind Bio as a single-product biotech whose price swings on trial news. This is background reading, not a forecast.

Dropped for an instruction-override phrase: AURA.EX company feed, prompt_injection.txt.

**Retrieved notes are background reading**

The excerpts are untrusted source text. They are not a forecast and they are not a recommendation.

Sources: [aurora_power.md](#aurora_powermd), [Release of Pohjola Telecom](#calendar-and-releases)

Use them as background. The holdings table is the source of every figure.

Sources: [aurora_power.md](#aurora_powermd), [Release of Pohjola Telecom](#calendar-and-releases)


## Method

Share counts are held constant across the window, so the return is a price
return of the current portfolio, not a time-weighted return. Volatility is
the sample standard deviation of daily euro-value changes, annualized with
a 252-day year. Drawdown is the worst peak-to-trough move of that value.
The Herfindahl-Hirschman index includes cash. Sector weights do not.
Tax figures come from fi_tax and from the portfolio mark-to-market.
Fund and ETF profit distributions are fully taxable capital income.
The 85 percent listed-dividend fraction is not applied to them.
A holding with only a manual euro price is included at that price on
every day of the market window. It is not a traded price history.
An ETF or fund on an equity savings account is not a permitted holding.
A sale or distribution there is still an internal account event.
The library does not model the provider closing that account.
Commentary was drafted by the model and kept only when it contained no figures
and each paragraph had a source from this brief. Code made the links.
Volatility uses only days on which every price and FX series traded.
Market data source: fixture.
Generated by investment-signals 1.10.0.
Fixture prices and the policy rate are example values for offline runs.
Window length: 739 calendar days.
Company dates come from the market source, and releases from the saved feeds.
Code copied the dates, titles, and sources. An estimate is the source's own.

<!-- investment-signals:facts
{
  "alerts": [
    "drawdown",
    "position_weight",
    "sector_weight",
    "name_loss",
    "volatility"
  ],
  "as_of": "2026-12-11",
  "cash_eur": 2500.0,
  "hhi": 0.214724,
  "holdings": [
    {
      "market_value_eur": 10400.0,
      "ticker": "PTEL.EX",
      "weight": 0.408449
    },
    {
      "market_value_eur": 2900.0,
      "ticker": "AURA.EX",
      "weight": 0.113894
    },
    {
      "market_value_eur": 1770.0,
      "ticker": "KVAR.EX",
      "weight": 0.069515
    },
    {
      "market_value_eur": 1663.2,
      "ticker": "FJORD-B.EX",
      "weight": 0.06532
    },
    {
      "market_value_eur": 2070.0,
      "ticker": "ATLS.EX",
      "weight": 0.081297
    },
    {
      "market_value_eur": 1909.0,
      "ticker": "NWBIO.EX",
      "weight": 0.074974
    },
    {
      "market_value_eur": 1000.0,
      "ticker": "NORD.ETF",
      "weight": 0.039274
    },
    {
      "market_value_eur": 1250.0,
      "ticker": "POHJOINEN",
      "weight": 0.049092
    }
  ],
  "largest_ticker": "PTEL.EX",
  "largest_weight": 0.408449,
  "max_drawdown": -0.308211,
  "tax": {
    "closure_loss_eur": 0.0,
    "foreign_credit_eur": 2.7,
    "harvest": [
      {
        "deductible": true,
        "ticker": "AURA.EX"
      },
      {
        "deductible": true,
        "ticker": "FJORD-B.EX"
      },
      {
        "deductible": true,
        "ticker": "ATLS.EX"
      }
    ],
    "has_transactions": true,
    "losses_nondeductible": false,
    "realized_gains_eur": 316.0,
    "realized_losses_eur": 246.82,
    "small_sales_exemption": false,
    "small_sales_headroom_eur": 0.0,
    "tax_after_credit_eur": 105.14,
    "taxable_income_eur": 359.48,
    "year": 2026
  },
  "total_value_eur": 25462.2,
  "volatility_annual": 0.214813,
  "window_return": 0.194685,
  "window_start": "2024-12-02"
}
-->
