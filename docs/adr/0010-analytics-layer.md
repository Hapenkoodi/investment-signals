# 0010. The analytics layer is a separate dbt project

## Status

Accepted

## Context

Questions such as "what did I hold on this day" need the data as tables for each day, security, and account. The app's files are not made for that. Portfolio analytics will ask more such questions.

## Decision

dbt builds a star schema in a DuckDB file from CSV files that the app exports. SQLite and the owner's files stay the only source, and the DuckDB file can be deleted and built again at any time. The dashboard does not read it.

The dbt project in `analytics/` has its own environment and lock file. In a shared one, dbt moved protobuf and python-dateutil, which the app uses, and mypy to older versions. The app starts dbt as a separate program through uv.

The return and the values are calculated in SQL again, not copied from the app. The export has the app's figures too, and a test compares the two. So a mistake in either one is found, unless both have the same mistake.

The keys are natural ones: ticker, account, and day. There is one owner and one source, so generated keys would only make the queries longer.

## Consequences

A change to how the app values the portfolio needs the same change in the models, or CI fails. There are two lock files to update. The history of holdings is not divided by account, because the holdings file names one account for each security. The models need a checkout of the repository.
