# 0006. Deterministic fi_tax, and no tax advice

## Status

Accepted

## Context

Finnish capital-gains, dividend, and equity-savings rules are specific enough to test. They are also specific enough that a model estimate would be the wrong place for a number someone might file.

## Decision

`src/fi_tax/` calculates the figures. The package does not call a model. The brief calls the library, and the tax commentator writes prose only. The library, the brief, and the README state that this is not tax advice and point at [vero.fi](https://www.vero.fi). A rule the code does not implement is labeled as uncertain in the output instead of being filled in.

## Consequences

`tests/test_fi_tax.py` and `evals/test_vero_examples.py` lock FIFO, the deemed acquisition cost, the paired 1,000 euro rule, dividends, equity-savings withdrawals, and closure losses. The portfolio file and the transaction file are not reconciled, so loss-harvest notes do not apply the deemed-cost choice. The sale simulator (`fi_tax/simulate.py`) reads the transaction lots, runs the same calculation with and without the sale, and does apply it. The sale suggestions (`fi_tax/suggest.py`) price every candidate with the same engine, so they hold no tax rules of their own. The result is a bookkeeping sketch, not a filing.
