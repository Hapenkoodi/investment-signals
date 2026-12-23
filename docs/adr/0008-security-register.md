# 0008. The security register is calculated from records and decisions

## Status

Accepted

## Context

The same security has an ISIN in a broker export, a ticker in the holdings file, and another name in the price source. Later work on data quality and analytics needs one record per security. A wrong join would mix two securities without anyone noticing, and a join has to be undone without repairing data by hand.

## Decision

The register saves two things: what each source says, and the owner's decisions. The groups and the chosen values are calculated from them each time by a function with no file or network access. Only an ISIN, an unambiguous ticker, or the owner joins records. A similar name asks a question. A decision is about codes, not about saved rows, so it still holds when a source is read again. A record remembers the number of its first security, so an undone join gives both numbers back.

RapidFuzz compares the names. Splink was looked at and is made for large data without shared codes. A few dozen securities with ISINs do not need it.

The register is its own SQLite file and does not write to the portfolio or the transactions. Lookups over the network are never automatic.

## Consequences

Undoing is safe and the result does not depend on the order of the imports. The owner answers some questions that a looser rule would have settled. The whole register is worked out on each visit to the page, which is fast enough for a personal portfolio but would not suit a large one. The portfolio pages do not use the register yet.
