# Security

investment-signals is a personal research tool. It runs on one machine, reads a private portfolio from local files, and sends prose prompts to an LLM provider. This page covers how to report a problem, what the project protects, and what to do when a secret leaks.

## Reporting a vulnerability

Use **Report a vulnerability** on the repository's Security tab, which opens a private advisory. Please do not open a public issue for a security problem. Expect a first reply within a week. Only the latest `main` is supported.

## What the project protects

| Data | Class | Where it lives |
| --- | --- | --- |
| Your portfolio, transactions, and tax figures | Confidential | `data/private/` on your machine. Git ignores it, and `tests/test_private_files.py` checks that only `.gitkeep` is tracked there. |
| API keys (`POE_API_KEY` and others) | Secret | Environment variables or a local `.env`. `.env.example` has empty values. The settings page shows only whether a key is set. |
| Code, fictional examples, and the public demo | Public | This repository and GitHub Pages. |

What leaves the machine:

- **To the LLM provider:** the prompt text. A dashboard brief names the companies and describes the situation in words. That prompt carries no amounts, because figures are computed in code and the model only writes prose ([ADR 0001](docs/adr/0001-llm-never-computes-numbers.md)). It also has the titles and summaries of recent company releases, with their figures removed. Poe passes prompts to the provider of the chosen model.
- **To an MCP client's model, when a client is connected:** the read-only MCP tools return portfolio amounts, returns, and tax figures. If that client uses Poe or another external model, those figures leave this machine in the client's prompt. The MCP server itself does not send them anywhere. See [docs/mcp.md](docs/mcp.md).
- **To market data sources:** tickers and date ranges (Yahoo Finance through yfinance, and the ECB).
- **To the web sites of company feeds:** an ordinary page request to each feed address you have saved on the Calendar page, when the market source is Yahoo Finance and the setting is on. The site sees your network address and the version of this app, but not your portfolio.
- **To your chat app, when you schedule the weekly message:** the summary, the number of alerts, and the names and dates of companies with an event in the coming week. It has no amounts, weights, or returns. The scheduler sends it, not this app, and the chat service can read it: a Telegram bot chat is not end-to-end encrypted. See [docs/weekly.md](docs/weekly.md).
- **Nothing else.** The dashboard binds to `127.0.0.1` only. CI and the public demo use the fictional example data, and CI needs no API key.

## Controls in this repository

- `gitleaks` scans every push and pull request. CI checks the gitleaks download against its published SHA256.
- `pip-audit` checks the locked dependencies (`uv.lock`) for known vulnerabilities on every push and pull request.
- Dependabot opens weekly pull requests for Python dependencies and GitHub Actions.
- Documents, news, and other retrieved text are untrusted. A document that tries to override the instructions is dropped and named in the brief, and the injection evals cover this.
- A feed address must be `https` and lead to a public web site. The app checks the address of the host and every redirect before it connects, so a feed cannot reach this machine or another device in the home network. An answer has a size and a time limit, and XML with a document type declaration is refused.
- The weekly message is plain text for one chat. A sentence of the model with a link, a file reference, or an instruction is left out of it, so a brief cannot make the scheduler attach a file. The bot token stays with the scheduler.
- A monthly Poe point cap (`POE_MONTHLY_POINT_LIMIT`) stops runs before they start once the month's use reaches it.

## If a secret leaks

1. **Poe API key:** revoke it at [poe.com/api/keys](https://poe.com/api/keys), create a new one, and update `.env`. Check the usage history on the same page for calls you did not make.
2. **Deploy key or other SSH key:** delete it under the repository's Settings, then Deploy keys, and create a new one.
3. **Key committed to Git:** revoking the key comes first, because the old value stays in Git history and in forks. Then remove it from history and force-push only if you also understand the effect on clones.
4. **Private portfolio data pushed:** make the repository private while you clean it, remove the files from history, and ask GitHub Support to purge cached views if needed.

Record what happened and what changed in a short note in `docs/`, so the same gap is closed for good.
