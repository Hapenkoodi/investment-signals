# 0004. Local data and a localhost dashboard

## Status

Accepted

## Context

Holdings and transactions are private. A public site that stored them would need accounts, hosting, and a data policy this project does not have. The dashboard still has to be something a reviewer can run.

## Decision

Portfolio and transaction files live in gitignored `data/private/`. The first `web` start copies the fictional examples there when the files are missing. `investment-signals web` binds to `127.0.0.1` only. A later public demo will be a static site built from those examples, not a hosted copy of a user's portfolio.

## Consequences

The interactive app has no public deployment. API and Playwright tests use temporary files. The screenshots in `docs/screenshots/` are from the demo data. `investment-signals export-demo` writes a static site from the fictional examples, and the GitHub Pages workflow publishes that site only.

Since 0.6.18, `--host` can open the dashboard to a home network for testing from another computer. Since 0.7.4, `127.0.0.1` keeps working next to the address given with `--host`. The default stays `127.0.0.1`. Any other address prints a warning, because the dashboard has no login. A login is planned before any use beyond a trusted home network.
