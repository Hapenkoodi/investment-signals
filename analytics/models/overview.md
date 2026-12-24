{% docs __overview__ %}

# Investment Signals: the data model

These dbt models turn the raw data of [Investment Signals](https://github.com/Hapenkoodi/investment-signals) into a star schema in DuckDB. This page is made from a fictional portfolio. The companies, prices, and trades are made up.

- **staging** gives the raw files types and one way of writing.
- **intermediate** counts units over splits, and prices in euros for every day.
- **marts** has what to query: `dim_security`, `dim_account`, and `dim_date`, and the facts about trades, dividends, holdings, and returns.

Start from `fct_holdings` or `fct_period_returns` under *Projects → investment_signals → models → marts*. The round button in the corner opens the lineage graph.

The app calculates its figures in Python, and these models calculate them again in SQL. The test `figures_match_the_app` fails when the two differ.

{% enddocs %}
