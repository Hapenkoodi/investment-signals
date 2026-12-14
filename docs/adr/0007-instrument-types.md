# 0007. Stocks, ETFs, and funds are different instruments

## Status

Accepted

## Context

The portfolio file only described shares. Finnish fund profit shares and listed ETF distributions are taxed as capital income in full, while a listed-company dividend is 85 percent taxable. An equity savings account may hold listed shares, not fund units or ETFs. Some funds have no exchange ticker.

## Decision

A holding and a transaction row may set `instrument` to `stock`, `etf`, or `fund`. The field is optional and defaults to `stock`. Fund and ETF distributions use a 100 percent taxable fraction. Sales of those instruments keep FIFO and the 20/40 percent deemed acquisition cost. A manual `price_eur` and `price_date`, or `manual_prices.csv` beside the portfolio, marks a fund that has no market series. An ETF or fund on an equity savings account produces a warning. The sale or distribution on that account is still an internal event.

## Consequences

Existing files keep working. Missing fundamentals for an ETF or fund are blank, and the sector chart groups them by instrument. The library does not scrape bank sites, and it does not model a provider closing an equity savings account that holds a forbidden instrument.
