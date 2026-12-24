# What the return and the risk are made of

The Analysis page under Portfolio takes the return and the risk apart. Code computes every figure. They describe the past, and none of them is investment advice.

## Return

The page has the periods of the portfolio page. All figures are in euros, without cash, and with dividends before tax.

| Figure | Formula |
| --- | --- |
| Time-weighted return | The value of the units held the evening before at the day's close, plus their dividends, divided by their value the evening before. The days are multiplied together. It is the total return of the portfolio page. |
| Part of a holding | The sum over the days of: its gain that day ÷ the value of all holdings the evening before × how much the portfolio had grown by then. |
| Price, currency, and dividend parts | With the price p and the rate r the evening before, and P and R on the day: units × (P − p) × R, units × p × (R − r), and units × dividend × R. |
| Euros | Value at the end − value at the start − purchases with fees + sales after fees + dividends. |
| Money-weighted return | The growth over the whole period at which the opening value and the purchases grow into the sales, the dividends, and the closing value. It is not a yearly rate. |

The parts add up to the time-weighted return exactly. The page checks it and shows an error instead of the table if they do not.

The time-weighted return does not depend on when you added money. The money-weighted return does. When they differ, the difference is the timing of your purchases and sales.

A holding without a price history is left out and named. When the trades do not lead to the units held, the holding is left out of the euros and the money-weighted return, because a missing purchase would look like a gain.

## Return by month

The time-weighted return of each calendar month, from all saved prices. The months multiply together into the return of the whole time. A star marks a time that is shorter than a full month or year, and an empty cell has no prices. The colour is full at 8 percent up or down.

## World map

The shares of the invested capital by country, without cash. A fund is split into its countries when they are known. The list next to the map has the same shares, and names every place that is too small to draw. `scripts/build_world_map.py` made the outlines from Natural Earth, which is in the public domain.

## Risk

The risk figures use the 52 latest weeks and today's holdings. The changes are weekly, because exchanges close at different hours and the value of a fund comes days later.

| Figure | Formula |
| --- | --- |
| Movement in a year | Standard deviation of the weekly changes × √52 |
| Share of the risk | Weight × covariance with the portfolio ÷ variance of the portfolio |
| Correlation | Pearson correlation of the weekly changes of two holdings |

The table of correlations has the 15 largest holdings. The lists under it have the most and least alike pairs of all holdings.

The shares add up to 100 percent. A holding without a year of prices is left out and named.

## Scenarios

Each one is an assumption times today's value. The assumption is printed next to the result. It does not tell how likely it is, and it is not a forecast.

| Scenario | Assumption |
| --- | --- |
| Everything falls | Every holding loses 30%, bond funds too |
| The euro gets stronger | Every other currency loses 10% |
| Both at once | The two above |
| The largest sector falls | It loses 30%, inside funds too when their sectors are known |
| The largest holding halves | It loses 50% |
| The worst four weeks of the past year again | The same changes of prices and rates, with the units you have now |

## Limits

- The past year may not have had a crisis. Correlations and movements would then be too small for one.
- A fund counts in the currency it is priced in, not in the currencies of what it owns.
- A holding with only a manual price is in the scenarios, but not in the return or the risk.

`tests/test_portfolio_analytics.py` compares the figures with results worked out by hand, with a published example of the money-weighted return, and with the covariance matrix of NumPy.
