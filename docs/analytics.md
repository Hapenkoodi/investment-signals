# The analytics layer

The app keeps its data in the form that suits the app: a holdings file, a transactions file, and a SQLite file of prices. The analytics layer turns the same data into a star schema that is easy to query, with [dbt](https://github.com/dbt-labs/dbt-core) and [DuckDB](https://duckdb.org). It is separate from the dashboard, which never reads it.

The [documentation of the models](https://hapenkoodi.github.io/investment-signals/data-model/) is published with the demo, from the fictional portfolio. It has every table, column, and test, and the lineage graph.

## Build it

```bash
uv run investment-signals analytics --example   # the fictional portfolio, into build/analytics/
uv run investment-signals analytics             # your own, into data/private/analytics/
```

One command exports the raw data as CSV files, builds the models, and runs their tests. The first run installs dbt in `analytics/.venv`. After that nothing uses the network, and dbt's usage statistics are off. `--docs FOLDER` also writes the documentation. Documentation made from your own data has no rows of it, but it does have the paths of your folders.

Query the result with DuckDB:

```bash
uv run --project analytics python -c "
import duckdb
db = duckdb.connect('build/analytics/analytics.duckdb', read_only=True)
print(db.sql('from marts.fct_period_returns'))
"
```

## The model

```mermaid
erDiagram
    dim_security ||--o{ fct_trades : ticker
    dim_security ||--o{ fct_dividends : ticker
    dim_security ||--o{ fct_holdings : ticker
    dim_security ||--o{ fct_current_holdings : ticker
    dim_account ||--o{ fct_trades : account
    dim_account ||--o{ fct_dividends : account
    dim_account ||--o{ fct_current_holdings : account
    dim_date ||--o{ fct_trades : day
    dim_date ||--o{ fct_dividends : day
    dim_date ||--o{ fct_holdings : day
```

| Table | One row for each |
| --- | --- |
| `dim_security` | Security that is held or has a transaction |
| `dim_account` | Account |
| `dim_date` | Calendar day from the first trade or price to the last |
| `fct_trades` | Buy or sell |
| `fct_dividends` | Dividend received |
| `fct_holdings` | Security on each day it was held |
| `fct_current_holdings` | Holding now, valued as on the portfolio page |
| `fct_portfolio_days` | Day, with the return of the whole portfolio |
| `fct_period_returns` | Period of the portfolio page |

`staging` gives the raw files types and one way of writing. `intermediate` counts units over splits, and prices in euros for every day.

## Tests

The app calculates its figures in Python, and the models calculate them again in SQL. The test `figures_match_the_app` compares the value of each holding, the total value, the unrealised gain, and the change and the total return of all six periods. It fails when any of them differs by more than one millionth. The other tests check keys, links between the tables, and allowed values, and a unit test counts units over two splits. CI builds and tests everything from the fictional data.

Tax is not in the models. It stays in `fi_tax`.
