# Security

investment-signals is a personal research tool. It runs on one machine, reads a private portfolio from local files, and sends prose prompts to an LLM provider. This page covers how to report a problem, what the project protects, and what to do when a secret leaks.

## Reporting a vulnerability

Use **Report a vulnerability** on the repository's Security tab, which opens a private advisory. Please do not open a public issue for a security problem. Expect a first reply within a week. Only the latest `main` is supported.

## What the project protects

| Data | Class | Where it lives |
| --- | --- | --- |
| Your portfolio, transactions, and tax figures | Confidential | `data/private/` on your machine. Git ignores it, and `tests/test_private_files.py` checks that only `.gitkeep` is tracked there. Each command and the dashboard close the folder and its files from other users of the machine. The files are not encrypted. |
| The analytics database, when you build it | Confidential | `data/private/analytics/`, in a folder that only your user can open. dbt's usage statistics are turned off. |
| The dashboard password | Secret | Only a salted scrypt hash, in `data/private/password-hash`, which only your user can read. |
| Keys of the import API, when you make one | Secret | Only a SHA-256 hash, in `data/private/api-keys.json`, which only your user can read. A key is 256 random bits. |
| API keys (`POE_API_KEY` and others) | Secret | Environment variables or a local `.env`. `.env.example` has empty values. The settings page shows only whether a key is set. |
| Code, fictional examples, and the public demo | Public | This repository and GitHub Pages. |

What leaves the machine:

- **To the LLM provider:** the prompt text. A dashboard brief names the companies and describes the situation in words. That prompt carries no amounts, because figures are computed in code and the model only writes prose ([ADR 0001](docs/adr/0001-llm-never-computes-numbers.md)). It also has the titles and summaries of recent company releases, with their figures removed. Poe passes prompts to the provider of the chosen model.
- **To an MCP client's model, when a client is connected:** the read-only MCP tools return portfolio amounts, returns, and tax figures. If that client uses Poe or another external model, those figures leave this machine in the client's prompt. The MCP server itself does not send them anywhere. See [docs/mcp.md](docs/mcp.md).
- **To market data sources:** tickers and date ranges (Yahoo Finance through yfinance, and the ECB).
- **To OpenFIGI, only when you run `investment-signals securities figi`:** the ISINs in the security register. The service learns which securities you follow, but not how many you own. The command asks first. LEI codes come from a file you download, so nothing is sent for them.
- **To Metsätilat.fi, only when you press the button:** a request for the one listing whose link you gave. The site sees your network address, the version of this app, and which listing it was.
- **To the web sites of company feeds:** an ordinary page request to each feed address you have saved on the Calendar page, when the market source is Yahoo Finance and the setting is on. The site sees your network address and the version of this app, but not your portfolio.
- **To your chat app, when you schedule the weekly message:** the summary, the number of alerts, and the names and dates of companies with an event in the coming week. It has no amounts, weights, or returns. The scheduler sends it, not this app, and the chat service can read it: a Telegram bot chat is not end-to-end encrypted. See [docs/weekly.md](docs/weekly.md).
- **To your own devices, when you start the dashboard with `--host`:** the pages, after logging in. The address is plain `http`. See [Use it from another device](README.md#use-it-from-another-device).
- **Nothing else.** The dashboard binds to `127.0.0.1` by default. CI and the public demo use the fictional example data, and CI needs no API key.

## Controls in this repository

- **Login.** The dashboard does not start on any address other than this machine's own without a password. Every page is behind the login by default. Only the login form and the style and script files are open. If the password file is removed or damaged while the dashboard is on the network, nobody gets in.
- **Sessions.** The cookie is `HttpOnly` and `SameSite=Strict`, and `Secure` over `https`. The server keeps only a hash of it in memory. A session ends after 12 hours without use, after 7 days at most, on logging out, on a new password, and on a restart. Pages behind the login are not stored by the browser.
- **Wrong passwords.** Five in 15 minutes from one address stop the tries from there. One password is checked at a time.
- **Import API.** It is off until you make a key. A login does not open it, and a key does not open the pages. A key can only send trades or prices and reads nothing of yours, except that the answer tells whether a row is new and what is wrong with it. A request can have 1 MB and 1,000 rows, and a key 60 requests a minute. The app opens no address that a sender gives. See [docs/api.md](docs/api.md).
- **Without a password,** the dashboard answers only to this machine's own names, so a web site cannot reach it by pointing its own name at `127.0.0.1`.
- `gitleaks` scans every push and pull request. CI checks the gitleaks download against its published SHA256.
- `pip-audit` checks the locked dependencies (`uv.lock`) for known vulnerabilities on every push and pull request.
- Dependabot opens weekly pull requests for Python dependencies and GitHub Actions.
- Documents, news, and other retrieved text are untrusted. A document that tries to override the instructions is dropped and named in the brief, and the injection evals cover this.
- A feed address must be `https` and lead to a public web site. The app checks the address of the host and every redirect before it connects, so a feed cannot reach this machine or another device in the home network. An answer has a size and a time limit, and XML with a document type declaration is refused.
- The weekly message is plain text for one chat. A sentence of the model with a link, a file reference, or an instruction is left out of it, so a brief cannot make the scheduler attach a file. The bot token stays with the scheduler.
- The release workflow runs only after a merge to `main`. Its token can write to this repository and ends with the run.
- The health message has no data of the portfolio. It names the systemd units that you chose.
- A monthly Poe point cap (`POE_MONTHLY_POINT_LIMIT`) stops runs before they start once the month's use reaches it.

## If a secret leaks

1. **Poe API key:** revoke it at [poe.com/api/keys](https://poe.com/api/keys), create a new one, and update `.env`. Check the usage history on the same page for calls you did not make.
2. **Deploy key or other SSH key:** delete it under the repository's Settings, then Deploy keys, and create a new one.
3. **Dashboard password:** run `investment-signals password` and choose a new one. That logs out every browser.
4. **Key of the import API:** run `investment-signals api remove` and the name of the system, and make a new one. Check on the API page what has arrived.
5. **Key committed to Git:** revoking the key comes first, because the old value stays in Git history and in forks. Then remove it from history and force-push only if you also understand the effect on clones.
6. **Private portfolio data pushed:** make the repository private while you clean it, remove the files from history, and ask GitHub Support to purge cached views if needed.

Record what happened and what changed in a short note in `docs/`, so the same gap is closed for good.
