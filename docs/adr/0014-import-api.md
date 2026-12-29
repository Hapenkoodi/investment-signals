# ADR 0014: An import API that takes one format

## Status

Accepted, 29 December 2026.

## Context

Trades come in from broker files, one person at a time. Someone who runs this code next to another system wants that system to send its data without a file. Two ways were considered: this app fetches from each system, or each system sends to this app.

## Decision

- The other system sends. The app has one documented format and no code for any sender. It opens no address that a sender gives.
- Only trades and prices in the first version. Holdings can also be calculated from trades, so two sources for them could disagree.
- The sender's name and id are saved in the notes of the trade, not in a second store. The trade and its id are then written, replaced, and backed up together.
- A request is saved as a whole or not at all, and `dry_run` checks it first.
- The API is off without a key. The login gate checks the key before the body is read. A session does not open the API, so a web page in the owner's browser cannot use it.
- The path has `v1`. A change that would break a sender needs a `v2`.

## Consequences

- Every sender has to change its data to this format.
- The format cannot be changed freely any more.
- The usual reference page for such an API loads scripts from another site, so the dashboard shows a page of its own, made from the same description.
- A trade whose ticker was changed later in the app is refused when it is sent again with the old ticker. Nothing is saved twice because of that.
