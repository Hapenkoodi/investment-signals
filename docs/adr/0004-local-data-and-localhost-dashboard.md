# 0004. Local data and a localhost dashboard

## Status

Accepted

## Context

Holdings and transactions are private. A public site that stored them would need accounts, hosting, and a data policy this project does not have. The dashboard still has to be something a reviewer can run.

## Decision

Portfolio and transaction files live in gitignored `data/private/`. The first `web` start copies the fictional examples there when the files are missing. `investment-signals web` binds to `127.0.0.1` by default. A later public demo will be a static site built from those examples, not a hosted copy of a user's portfolio.

## Consequences

The interactive app has no public deployment. API and Playwright tests use temporary files. The screenshots in `docs/screenshots/` are from the demo data. `investment-signals export-demo` writes a static site from the fictional examples, and the GitHub Pages workflow publishes that site only.

Since 0.6.18, `--host` can open the dashboard to a home network for testing from another computer. Since 0.7.4, `127.0.0.1` keeps working next to the address given with `--host`. The default stays `127.0.0.1`.

Since 1.0.0, any other address needs a password, and the dashboard does not start there without one. There is one user, so there is one password and no accounts. Two existing solutions were checked first. Starlette's `SessionMiddleware` keeps the session in the cookie, so the server cannot end it. The user libraries bring a database and accounts that one person does not need. So the login is a small module of its own, `web/login.py`, with scrypt from the Python standard library and no new dependency. The traffic is plain `http`, so use beyond a home network goes through a VPN.
