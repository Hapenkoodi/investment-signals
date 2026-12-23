# Data checks

The Data page under Portfolio checks the saved data behind your figures. The checks only read. They repair nothing, call no network, and no figure depends on them.

An **error** can make a figure wrong or leave it out. Correct the data, and it goes away. A **warning** is unusual, but it can be right. Look at it, and choose **This is correct** if it is. The mark is saved in `data/private/data-checked.json` and can be undone. If the value changes, the warning comes back.

## Rules

| Data | Rule | Kind | Why |
| --- | --- | --- | --- |
| Prices | A close is above zero | Error | A zero or negative close stops the calculation of the whole portfolio. |
| Prices | One close for each day | Error | Only the last of two closes on one day is used. |
| Prices | No gap over 7 days | Warning | The last known close is used for the missing days. |
| Prices | No change over 25% between two closes | Warning | It can be real news, a split that was not adjusted, or a wrong price. |
| Holdings | Every holding has a price | Error | A holding without a price is left out of the total value. |
| Holdings | The latest close is at most 7 days old | Error | The portfolio is valued on the last day that every holding has a price for, so one old price holds the whole value back. |
| Holdings | A manual price is at most 31 days old | Warning | The value of the holding stays at the old price. |
| Holdings | The holding has the currency of its price | Error | The price would be converted with the wrong rate. |
| Currencies | Every currency has a euro rate | Error | A holding in that currency cannot be valued in euros. |
| Currencies | The latest rate is at most 7 days old | Error | An old rate holds the whole value back, as an old price does. |
| Currencies | A rate is above zero | Error | A zero or negative rate stops the calculation of the whole portfolio. |
| Currencies | No gap over 7 days | Warning | The last known rate is used for the missing days. |
| Currencies | No change over 5% between two rates | Warning | Large currencies move this much in a day very rarely. |
| Dividends | A dividend is above zero | Error | It would lower the total return. |
| Dividends | One dividend for each day | Error | The same dividend would count twice in the total return. |
| Dividends | A dividend is at most 15% of the price | Warning | It can be an extra dividend, or an amount in the wrong unit. |
| Trades | The transactions file can be read | Error | Tax and total return need it. |
| Trades | No trade is in the future | Error | It would already count in the holdings and in tax. |
| Trades | No two rows are alike | Warning | An order can be filled in equal parts, but a row can also be imported twice. |
| Trades | A trade in euros has the rate 1 | Error | Another rate changes its cost and its tax. |
| Trades | The rate of a trade is within 5% of that day's rate | Warning | A rate the wrong way round is a common mistake. |
| Trades | The price of a trade is within 30% of that day's close | Warning | It can be a wrong price, a wrong currency, or a split. |

The age of a price is counted from today. The example prices end on a fixed day, so their age is counted from that day. The price of a trade is compared with a close that is not adjusted for dividends, and splits since the trade are taken into account.

The rules are in `src/investment_signals/plugins/investing/quality.py`. `tests/test_quality.py` has broken, made-up data for each of them.

## Behind a figure

Total value, Change, Unrealised gain, and Tax estimate on the portfolio page are links. Each opens a page with the rule, the inputs with the source and the day of each price and rate, and their sum. The sum is worked out again from the saved data and compared with the figure. These pages are in euros, also when the portfolio page shows another currency.

## In a terminal

```bash
uv run investment-signals check-data
```

It prints the findings that are not marked as correct. The exit code is 0 without errors, 1 with an error, and 2 when the files cannot be read. The output has the names of your holdings, so do not run it where others can read the log.
