# investment-signals

[![CI](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml/badge.svg)](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/Hapenkoodi/investment-signals?label=version)](https://github.com/Hapenkoodi/investment-signals/releases/latest)

A small multi-agent research platform for a weekly portfolio brief. The core is domain-agnostic. Agents write the prose. Every figure, including tax and the per-stock indicators, comes from code. A second plugin follows Finnish forest-property listings on the same core.

**Not financial advice.** Nothing in this repository is a recommendation to buy, sell, or hold any security. **Not tax advice.** `fi_tax` is a deterministic sketch of selected Finnish rules for tests and personal bookkeeping. Confirm every figure with [vero.fi](https://www.vero.fi) or a tax advisor before you file.

**[Live demo](https://hapenkoodi.github.io/investment-signals/)** — the fictional portfolio only. The companies, tickers (`.EX`), prices, and news are made up, so the demo can show a winner, a loser, a sell-off, and every alert without saying anything about a real listing. The period chips (1M to 2Y) work on the static site.

![Dashboard, value chart, and brief timeline](docs/screenshots/demo.gif)

- **Figures come from code.** The model writes prose only. A guardrail drops a draft that contains a figure. A number inside a name, such as Q3, 5G, or S&P 500, is allowed.
- **The run is visible.** Named stages, tool calls, a blocked injection, and cost are traced. CI runs the tests and the evals.
- **Private data stays local.** `data/private/` is gitignored. The dashboard binds to `127.0.0.1` unless you pass `--host`, and then it does not start without a password. The public demo is fiction.

The version history is [CHANGELOG.md](CHANGELOG.md). Each version from 1.0.0 on is also a [release](https://github.com/Hapenkoodi/investment-signals/releases). There is no v0.5.

## What this project demonstrates

| Skill | Where it shows up |
| --- | --- |
| Agent orchestration | [`core/orchestrator.py`](src/investment_signals/core/orchestrator.py) runs named stages. Commentary runs concurrently under one parent span. [`tests/test_core.py`](tests/test_core.py) checks that nesting. Introduced in [PR #1](https://github.com/Hapenkoodi/investment-signals/pull/1). |
| Evals | [`evals/test_golden_brief.py`](evals/test_golden_brief.py) locks a hand-built price path and `examples/sample_brief.md`. [`evals/test_vero_examples.py`](evals/test_vero_examples.py) locks the Vero.fi examples. CI uploads `python -m evals.report`. Expanded in [PR #2](https://github.com/Hapenkoodi/investment-signals/pull/2). |
| Guardrails (no-figures rule) | [`core/guardrails.py`](src/investment_signals/core/guardrails.py) retries a draft that contains a figure, then replaces it. A number inside a name, such as Q3 or S&P 500, is allowed. Covered by `test_a_digit_in_the_draft_is_replaced` in [`evals/test_guardrails.py`](evals/test_guardrails.py) and by `test_digit_guardrail_retries_then_replaces` in [`tests/test_core.py`](tests/test_core.py). |
| Prompt-injection defence | The same module drops a document that tries to override the instructions. [`examples/news/prompt_injection.txt`](examples/news/prompt_injection.txt) is named in the brief and not quoted. `test_example_brief_uses_tools_and_rejects_the_injection` in [`tests/test_brief.py`](tests/test_brief.py) and `test_injection_samples_are_caught_and_ordinary_notes_are_not` in [`evals/test_guardrails.py`](evals/test_guardrails.py). |
| Cost tracking | [`core/observability.py`](src/investment_signals/core/observability.py) records tokens and a USD cost on each run. [`core/storage.py`](src/investment_signals/core/storage.py) keeps the spans and the usage rows in SQLite. The dashboard lists them. The fake provider is priced at zero. Poe prices in the log are planning estimates, not an invoice. |
| Data modelling (dbt, DuckDB) | [`analytics/`](analytics/) builds a star schema from the app's data, and a dbt test compares its figures with the app's. See [docs/analytics.md](docs/analytics.md) and the [published model documentation](https://hapenkoodi.github.io/investment-signals/data-model/). |
| Testing and CI (unit, golden, end to end) | [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs lint, format, mypy, `pytest tests`, `pytest evals`, the eval report, and the example brief. [`tests/test_web_api.py`](tests/test_web_api.py) covers the dashboard API. [`tests/test_web_ui.py`](tests/test_web_ui.py) is the Playwright walk-through with the fake provider, added in [PR #3](https://github.com/Hapenkoodi/investment-signals/pull/3). |
| Plugin architecture | [`plugins/base.py`](src/investment_signals/plugins/base.py) is the port. [`plugins/registry.py`](src/investment_signals/plugins/registry.py) lists `investing` and `forest`. The CLI command `investment-signals plugins` prints that list. |
| API design | [`web/import_api.py`](src/investment_signals/web/import_api.py) takes trades and prices from other systems: a key for each, a dry run, all or nothing, and no duplicates when a request is sent again. See [docs/api.md](docs/api.md) and the [published reference](https://hapenkoodi.github.io/investment-signals/api.html). |
| Deterministic Finnish tax logic | [`src/fi_tax/`](src/fi_tax/) does not call a model. [`tests/test_fi_tax.py`](tests/test_fi_tax.py) and [`evals/test_vero_examples.py`](evals/test_vero_examples.py) cover FIFO, the deemed acquisition cost, the paired 1,000 euro rule, dividends, and equity-savings closure. Wired into the brief in [PR #2](https://github.com/Hapenkoodi/investment-signals/pull/2). |
| Local-first privacy | `data/private/` is gitignored. The example files are fiction. `investment-signals web` binds to `127.0.0.1` by default, and any other address needs a password. See [ADR 0004](docs/adr/0004-local-data-and-localhost-dashboard.md) and [PR #3](https://github.com/Hapenkoodi/investment-signals/pull/3). |

## How this was built

AI coding agents developed this repository from written specifications. Each version was delivered as a pull request, and CI ran lint, types, tests, and evals on that pull request. The repository owner acted as product owner and architect: requirements, review, and the decisions in [`docs/adr/`](docs/adr/). Agents also wrote tests and evals, and were used in review.

Each version was merged to `main` after CI passed. The pull requests are listed in [CHANGELOG.md](CHANGELOG.md).

## Metrics

Counts below are from this tree. `uv run pytest --collect-only` collects **930** tests: **920** under `tests/` and **10** under `evals/`. CI runs those two directories as separate steps, then prints coverage. The badge at the top of this file is the GitHub Actions status for [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

| Metric | Status |
| --- | --- |
| Tests collected by `uv run pytest` | 930 (920 in `tests/`, 10 in `evals/`) |
| Line coverage of `investment_signals` and `fi_tax` | 91%, from `pytest tests --cov` then `pytest evals --cov-append` |
| CI | The badge above |
| Cost per brief with a live model | About 0.002 USD (about 63 Poe points) with Claude-Haiku-5.5, 14 s. See [docs/metrics/live-2026-12-15.md](docs/metrics/live-2026-12-15.md). |
| Guardrails with a real model | Haiku, Sonnet, and Gemini Flash each kept the figure rule on the first draft, and the planted injection was dropped. One run per model. |
| Model comparison | Haiku about 0.002 USD, Gemini 3.8 Flash 0.004 USD, Sonnet 5.5 0.021 USD per brief, from Poe's usage history. |
| Model evaluation | On 12 made-up tasks, three times each: Haiku 36/36, Sonnet 36/36, Gemini Flash 34/36. The marks look for words and missed some mistakes. See [docs/evaluation.md](docs/evaluation.md#the-first-live-run). |

The fake provider used in CI is priced at zero in code. Poe amounts in the run log are estimates from `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION`. The live figures above come from Poe's usage history.

The public demo shows a brief recorded with Claude-Haiku-5.5 in [`examples/live/demo_run.json`](examples/live/demo_run.json). CI has no API key, so `export-demo` reuses that recording while it matches the example portfolio and date, and falls back to the fake provider otherwise. Re-record it with `investment-signals live-eval --provider poe --record examples/live/demo_run.json`.

## Decisions

- [0001. The LLM never computes numbers](docs/adr/0001-llm-never-computes-numbers.md)
- [0002. Domain-agnostic core plus plugins](docs/adr/0002-core-plus-plugins.md)
- [0003. PydanticAI plus a thin asyncio orchestrator](docs/adr/0003-pydanticai-and-asyncio.md)
- [0004. Local data and a localhost dashboard](docs/adr/0004-local-data-and-localhost-dashboard.md)
- [0005. LLM provider behind an interface, defaulting to Poe](docs/adr/0005-llm-provider-interface.md)
- [0006. Deterministic fi_tax, and no tax advice](docs/adr/0006-deterministic-fi-tax.md)
- [0007. Stocks, ETFs, and funds are different instruments](docs/adr/0007-instrument-types.md)
- [0008. The security register is calculated from records and decisions](docs/adr/0008-security-register.md)
- [0009. Data checks report and never repair](docs/adr/0009-data-checks.md)
- [0010. The analytics layer is a separate dbt project](docs/adr/0010-analytics-layer.md)
- [0011. Checked sources and an evaluation without a judge model](docs/adr/0011-sources-and-evaluation.md)
- [0012. Forest listings without scraping](docs/adr/0012-forest-listings-without-scraping.md)
- [0013. One listing page on request](docs/adr/0013-one-listing-page-on-request.md)
- [0014. An import API that takes one format](docs/adr/0014-import-api.md)

## Architecture

```mermaid
flowchart LR
  CLI[Typer CLI] --> ORCH[Async orchestrator]
  ORCH --> TOOLS[Tool registry]
  ORCH --> GUARD[Guardrails]
  ORCH --> TRACE[Traces and cost log]
  TRACE --> DB[(SQLite)]

  subgraph plugin [Investing plugin]
    DATA[Data agent]
    NEWS[News and report reader]
    RISK[Risk analyst]
    TAXC[Tax commentator]
    COORD[Coordinator]
  end

  ORCH --> DATA
  ORCH --> NEWS
  ORCH --> RISK
  ORCH --> TAXC
  ORCH --> COORD
  DATA --> MKT[Market data port]
  MKT --> FIX[Fixture]
  MKT --> YF[yfinance]
  MKT --> ECB[ECB rate]
  NEWS --> RAG[LanceDB]
  RISK --> CALC[Deterministic metrics]
  TAXLIB[fi_tax] --> BRIEF[Markdown brief]
  COORD --> BRIEF
  DATA --> LLM
  NEWS --> LLM
  TAXC --> LLM
  COORD --> LLM

  subgraph llm [LLM port]
    LLM[Text completer]
    POE[Poe]
    FAKE[Fake provider]
  end

  FOREST[Forest listings] --> ORCH
```

PydanticAI is the default agent runtime. The pipeline only depends on a text-completion port, so tests run the same agents against a scripted `FunctionModel`. OpenAI, Anthropic, and Ollama are constructed in `build_model` and are not required for this version.

Tools are called by the orchestrator, not by the model. The data agent, the news reader, and the coordinator receive a situation described in words. Alerts, tables, and the machine-readable facts block are rendered in code.

| Piece | Where | What it does |
| --- | --- | --- |
| Orchestrator | `core/orchestrator.py` | Runs named stages. Commentary agents run concurrently under one parent span. |
| Tool registry | `core/tools.py` | Prices, FX, fundamentals, the policy rate, and document search. |
| Memory | `core/memory.py` | LanceDB search. CI uses a hashing embedder, not a Poe embedding call. A SQLite store implements the same port. |
| Guardrails | `core/guardrails.py` | Drops documents that try to override the instructions. Rejects model prose that contains a figure, retries once, then replaces the draft. Names such as Q3, 5G, and S&P 500 pass. |
| Observability | `core/observability.py` | OpenTelemetry-style spans, a token and cost log, optional Langfuse export. |
| Storage | `core/storage.py` | SQLite for the brief, the spans, and the usage rows. LanceDB is a sibling directory. |
| Providers | `core/llm.py` | Poe via the OpenAI-compatible Chat Completions API. Outputs are validated with Pydantic and retried, because Poe does not accept JSON-schema response formats. |
| Tax | `fi_tax` | No model calls. FIFO, deemed acquisition cost, the paired 1,000 euro rule, brackets, dividends, a capped foreign credit, equity-savings withdrawals, and the loss when that account is closed. |

The brief searches LanceDB. `HashingEmbedder` is the deterministic embedding used in tests and CI. A later embedder can replace it without changing the store. The LLM provider stays a separate port, so Poe, the fake provider, and the reserved OpenAI, Anthropic, and Ollama constructors do not affect retrieval.

## Quickstart

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
uv run investment-signals brief \
  --portfolio examples/portfolio.yaml \
  --provider fake \
  --news examples/news \
  --reports examples/reports \
  --transactions examples/transactions.csv
```

That command needs no API key and no network. It reads `examples/market/` and writes the run log to `data/private/signals.db`. LanceDB uses `data/private/signals.lance`, which is gitignored with the rest of `data/private/`. `--provider auto` uses the fake provider when `POE_API_KEY` is unset. Omit `--transactions` and the tax section still shows unrealized results, with realized tax left blank.

Copy `.env.example` to `.env` when you want a live model. The CLI loads `.env` without overriding variables that are already set.

```bash
uv run investment-signals brief \
  --portfolio examples/portfolio.yaml \
  --provider poe \
  --market yfinance \
  --news examples/news
```

`POE_MODEL` selects the Poe bot name. The default is `Claude-Haiku-5.5`. The base URL is `https://api.poe.com/v1`. Every Poe request sends `extra_body.web_search` set to false, so a bot does not pull web pages into the prompt. `POE_REASONING_EFFORT` defaults to `low` and is sent as `extra_body.reasoning_effort`. Set it empty to omit that field. These two fields were not checked against a live bot in this repository. A bot that rejects `reasoning_effort` can leave the variable empty. `--market yfinance` also tries the ECB deposit facility rate and continues if that request fails.

A private portfolio belongs in `data/private/`. The committed files in `examples/` are fictional.

```bash
uv run investment-signals tax-estimate --transactions examples/transactions.csv
uv run investment-signals plugins
```

`plugins` lists `investing` and `forest`. The Forest page compares forest properties for sale with past sales ([docs/forest.md](docs/forest.md)).

## Local dashboard

The web UI listens on localhost unless you choose otherwise. It is not a public deployment. On first start it copies the fictional examples into `data/private/` if those files are missing. Later edits stay in that gitignored folder.

From a checkout, the same server starts with no subcommand. It opens a browser. `--no-browser` skips that.

```bash
uv run investment-signals
```

Installed as a tool, the wheel carries the fictional examples. A private portfolio is created under `~/.local/share/investment-signals` when the current directory has no `examples/` folder.

```bash
uv tool install "git+https://github.com/Hapenkoodi/investment-signals"
investment-signals
```

`uv run investment-signals web` is the same server. Open `http://127.0.0.1:8000`. To use it from another device, see [Use it from another device](#use-it-from-another-device). The interface is in English and follows [docs/design.md](docs/design.md): a dark theme by default, a light theme kept in the browser, KPI cards, and green or red only for gains and losses. Navigation is Portfolio, Watchlist, Runs, and Settings. Choose Fake to run without an API key. Poe is listed only when `POE_API_KEY` is set; otherwise the option is disabled and the page says why. With Poe, the form lists `Claude-Haiku-5.5` (the default), `Claude-Sonnet-5.5`, `Gemini-4-Hydrogen`, `Gemini-3.8-Flash`, `GPT-5.4`, and `Claude-Sonnet-4.5`, plus `POE_MODEL` when that name is not already in the list. `POE_MODELS` replaces the default list with a comma-separated set. A typed bot name is used for that run only and is stored on the run. Fake leaves the bot fields disabled. A Poe run also needs `POE_MONTHLY_POINT_LIMIT`. Before it starts, the app sums `cost_points` from `GET https://api.poe.com/usage/points_history` for the current UTC month and stops with a message when that sum is already at the limit. The next call's points are not known in advance, so the cap is the points already spent. The fake provider does not call Poe.

![Dashboard with holdings, tax estimate, and harvest notes](docs/screenshots/dashboard.png)

![The same portfolio at 390 pixels wide](docs/screenshots/dashboard-390.png)

![Holdings editor](docs/screenshots/holdings.png)

![A finished brief](docs/screenshots/brief.png)

![Watchlist with fixture prices](docs/screenshots/watchlist.png)

![Calendar with coming dates and company releases](docs/screenshots/calendar.png)

![Settings, with the API key hidden](docs/screenshots/settings.png)

The Transactions page under Portfolio accepts a Nordnet export. The file is previewed first: new, changed, and removed rows are listed, and the transactions file is written only after confirmation. Settings can turn on a monthly reminder. The reminder appears on the portfolio page until an import is saved that month. It is not sent to a phone.

![Nordnet import on the Transactions page, dark, 1440 pixels wide](docs/screenshots/import-1440-dark.png)

![Import preview with new and changed rows](docs/screenshots/import-preview-1440-dark.png)

![The same import form at 390 pixels wide](docs/screenshots/import-390.png)

Settings can turn on mention trends. The default is off. GDELT is free and needs no key. The app counts daily news mentions of the company name and marks the name when the latest day is clearly above that name's own usual level. The stock page shows the counts over time, the sources, and a short summary. The trend is not a buy or sell signal. If GDELT does not answer, the page shows a notice. The demo uses made-up counts. GDELT's About page, read on 20 December 2026, says the datasets are available without fee for academic, commercial, or governmental use. The API asked for at most one request every five seconds.

![Mention marker on the holdings table, dark, 1440 pixels wide](docs/screenshots/mentions-1440-dark.png)

![Mention trend detail with daily counts and sources](docs/screenshots/mention-detail-1440-dark.png)

![The same mention marker at 390 pixels wide](docs/screenshots/mentions-390.png)

The portfolio page shows a market-sentiment gauge from 0 to 100, labelled fearful, neutral, or greedy, and the components behind the score open under it. The gauge is our own calculation from volatility, momentum, and a breadth proxy. It is not CNN's Fear & Greed Index. It describes recent conditions and does not predict. Put/call and the high-yield bond spread are left out, because the price source does not publish a reliable series for them. The demo uses made-up series.

![Market sentiment, dark, 1440 pixels wide](docs/screenshots/sentiment-1440-dark.png)

![The same gauge at 390 pixels wide](docs/screenshots/sentiment-390.png)

The portfolio page shows total value, period change and the last session, unrealised gain, and the tax estimate. Each fund and ETF also shows its ongoing charge, the source, and the date. The charge comes from the price source when that source has one. Otherwise it is the percent entered on the holding. The page adds the known charges into a yearly euro cost at the current value. A missing charge is left blank and is left out of that total. The amount is an estimate, not a bill. Each fund and ETF can also carry a country split and a sector split. The split comes from the price source when that source has one, and otherwise from the holding. The sector and country charts open those funds up. A fund with no split stays in the ETF or Fund group. The sector alert uses the opened split when it is known. The page also estimates dividends for the next 12 months, holding by holding, before and after tax. A listed share is 85 percent taxable. An ETF distribution and a fund profit share are 100 percent taxable. The annual amount comes from the price source when that source has one, and otherwise from the holding. Each row shows the source and the date. The total is marked as an estimate. A missing amount is left blank and is left out of that total.

![Dividend forecast, dark, 1440 pixels wide](docs/screenshots/dividends-1440-dark.png)

![The same dividend forecast at 390 pixels wide](docs/screenshots/dividends-390.png)

Under those cards, an AI summary shows the model's headline and a few sentences, marked figures from code. The value chart uses a zero baseline. At 390 pixels wide, holdings become cards and the page does not scroll sideways. The header follows the system theme until the sun or moon control is used. Runs lists each brief, and the timeline is a bar chart. A new run reports the stage it is on, then opens the finished brief.

A ticker on the portfolio or the watchlist opens that name's indicators. P/E, EV/EBITDA, profit margin, revenue growth, and debt to equity come from the market source and stay blank when the source has no figure. Volatility, max drawdown, and a 95 percent one-day historical VaR are calculated from daily closes. Beta is the slope of this name's daily returns against the other holdings, or against the whole book for a watchlist name. Each row shows the source and the date. The footer prints the package version.

![Pohjola Telecom indicators, dark, 1440 pixels wide](docs/screenshots/indicators-1440-dark.png)

![The same indicators at 390 pixels wide](docs/screenshots/indicators-390.png)

`investment-signals mcp` serves read-only portfolio tools on stdin and stdout: the portfolio summary, one holding's return, the tax year, a sale preview that is not recorded (the same calculation as the dashboard's sale simulator), and a search of the local documents. There is no trading tool. [docs/mcp.md](docs/mcp.md) shows how to connect an OpenClaw assistant. The server stays on this machine. When the assistant answers, the tool figures are in the prompt its model sees.

The watchlist is a separate YAML file, `data/private/watchlist.yaml`, copied from [`examples/watchlist.yaml`](examples/watchlist.yaml) on first start. Add a ticker with an optional note and target price. The page shows the fixture or Yahoo price, the last session and the period change, a sparkline, and the fundamentals the market adapter already returns. Add to holdings opens the holding form with the ticker filled in and removes the name from the watchlist when the position is saved. Watch on a holding moves it the other way, and refuses to empty the portfolio. A brief includes a watchlist section only when Settings, `INVESTMENT_INCLUDE_WATCHLIST`, or `--include-watchlist yes` asks for it. The table is computed in code. The note under it is model text and still goes through the figure guardrail.

```bash
uv run investment-signals watchlist list
uv run investment-signals watchlist add SAGA.EX --note "Fictional name" --target 22.5
uv run investment-signals watchlist remove SAGA.EX
```

The page also suggests up to four new names a day, picked by rules in code from rising prices ([docs/design.md](docs/design.md#watchlist-suggestions)). Each one shows its industry, a sentence on what the company does, why it is there, its financial ratios, and its risk figures. Point at a name or tap it for a longer description, the sector, country, size, and links to the company's website and Yahoo Finance. Tick the ones you want and add them with one button. The day's list is saved in `data/private/suggestions.json` and stays the same all day, and earlier days are on the same page. A list is made only on a day when you open the page. With live prices the candidates come from Yahoo's stock screener. A suggestion is not investment advice.

"Total return" on the portfolio page shows how the holdings have done with dividends included, next to one index over the same period. The return is time-weighted, so money you add or take out does not count as a return. Trading fees, taxes, and cash are left out. Choose the index in Settings: MSCI World (the default, followed through an accumulating ETF), S&P 500, OMX Helsinki, OMX Helsinki 25, or none. OMX Helsinki 25 is available only without dividends, and the page says so. A holding with no saved prices, or a received dividend that the price source does not have, marks the figure as Incomplete and is named. Nothing is filled in by guessing ([docs/design.md](docs/design.md#total-return-and-the-comparison-index)). The comparison is not investment advice.

The Analysis page under Portfolio shows which holdings, currencies, and dividends the return came from, and how your own money did next to how the holdings did. It also has the return of each month, a world map of the countries, and shows which holdings bring the risk, which ones move together, and what today's holdings would lose in six scenarios. Each figure has its formula and its period ([docs/portfolio-analytics.md](docs/portfolio-analytics.md)).

![The Analysis page with the parts of the return](docs/screenshots/analysis.png)

The Prices page under Portfolio shows where each price comes from, and lists first the holdings that have none. Nordnet exports have ISINs but no tickers, so an unmapped security ends up there. Link it to its Yahoo Finance ticker, or enter a euro price and its date. Linking moves the holding and its trades to the ticker together and keeps the ISIN for the next import. An ISIN is never sent to Yahoo ([docs/design.md](docs/design.md#prices-and-isins)).

The Securities page under Portfolio has one record for each security. It joins what your files, broker exports, and the price source say, and shows the source, the day, and the rule behind each value. When two records only look alike, it asks you, and every answer can be undone. It does not change your holdings or trades ([docs/securities.md](docs/securities.md)).

![The Securities page with a question about two records](docs/screenshots/securities.png)

The Data page under Portfolio checks what your figures are made from: missing days, old prices, unusual changes, repeated rows, and wrong currencies. It only reports, and repairs nothing. A warning that is right can be marked as correct. The four key figures on the portfolio page are links to their rule, their inputs, and the source of each input. `investment-signals check-data` runs the same checks in a terminal ([docs/data-quality.md](docs/data-quality.md)).

![The Data page with a warning about a repeated row](docs/screenshots/data.png)

The Targets page under Portfolio keeps the share you want each company, or each sector, to have of your holdings. Enter a new sum, and the page divides it between the ones below their target, in euros and in approximate units at the latest price, with the price's source and date. It never suggests a sale. Names on the watchlist can have a target too, so new money can start a holding. If the targets do not add up to 100 percent, the page shows the difference. The targets are saved in `data/private/targets.yaml`, and the sum is not saved ([docs/design.md](docs/design.md#target-weights)). The division is a calculation from your own targets, not investment advice and not an order.

The Calendar page under Portfolio lists the coming earnings reports, ex-dividend dates, and dividend payments of your companies and watchlist names, and their latest releases. The dates come from the market source together with the prices, and a date it calls an estimate is marked as one. A missing date is left out. Releases come from the RSS or Atom feed of each company. Paste the feed addresses on the page, and they are saved in `data/private/feeds.yaml`. The same dates and releases are in a brief, where code copies the dates, titles, and sources, and the model only writes about them. One setting turns this off, and a brief then uses only your own files ([docs/design.md](docs/design.md#calendar-and-releases)).

Each holding and watchlist name has its own page: what the company does, its industry, country, size, and links to its website and Yahoo Finance, then the financial ratios, the risk figures, and the coming dates and releases. The ticker and the name of a security are links to the same page wherever they appear.

"Download the review file" on the Targets page makes one Markdown file of these figures, with a ready task, to attach to the AI chat you use. It has weights and percentages. Euro amounts and unit counts come along only when you tick the box. ISINs, accounts, trades, taxes, and your own notes are never in it. The app does not send the file, but it does tell which companies you own, so choose where you attach it.

`investment-signals weekly` writes a brief and prints a short message about it: the summary, the number of alerts, the company dates of the next seven days, and a link. A scheduler you already have runs it once a week and sends the message to your phone. [docs/weekly.md](docs/weekly.md) shows the job for OpenClaw and Telegram. The message has no amounts or weights, but it can name companies you own.

The portfolio page shows which holdings are rising or falling against their 50-day and 200-day averages, and what is new in the last five sessions, such as a new 52-week high. The page of a security has the same figures. The code computes them from the saved prices. They describe the past and are not investment advice.

Under Allocation the same page shows how much of the portfolio is priced in other currencies, how each rate has moved in twelve months, and what a fall of 10% would do to the value. A fund priced in euros can own companies in other currencies. That is said on the page but not guessed.

The Alerts page under Portfolio has three kinds of limits: the weight of a holding, its fall from the highest close of the last twelve months, and the target price of a watchlist name. `investment-signals alerts` checks them and prints a message only when something new is crossed, so a scheduler can run it every day. Code compares the figures. With Poe, a model may add one sentence without figures. A figure with a missing or old price is not checked, and the message says so once. The limits are saved in `data/private/alerts.yaml` and `data/private/watchlist.yaml` and are never in the message. [docs/alerts.md](docs/alerts.md) shows the job for OpenClaw and Telegram. An alert is not investment advice and not an order.

Settings live in `data/private/settings.yaml`. Precedence is environment variable, then that file, then the code default. `POE_REASONING_EFFORT` is the exception: if the variable is set, even to an empty string, the file is not used and an empty value omits the field. The page edits the default provider, whether a brief is written at start, Poe model and model list, monthly point cap, reasoning effort, web search, market source (`fixture` or `yfinance`), whether briefs include the watchlist, whether briefs include company dates and releases, the dashboard address in the messages to a phone, the theme default, the display currency, and the comparison index. With `yfinance`, closes and fundamentals are saved in `data/private/prices.sqlite`. The dashboard opens from that file and shows the date of the saved prices. A refresh runs in parallel in the background, and the saved prices remain when the machine is offline. Totals are calculated in EUR. USD or SEK divides by the latest euros-per-unit rate. Tax figures stay in EUR. `POE_API_KEY` is never typed or shown. The page only says whether the variable is set. Form posts send a token that must match an HttpOnly cookie. The server binds to `127.0.0.1` unless `--host` says otherwise. The page also tells whether a password is on, and has the button to log out.

The default provider is automatic: Poe when `POE_API_KEY` is set, and the fake provider otherwise. With Poe and a monthly point cap, the dashboard writes one brief when it starts. A second start on the same day does not write another, so restarts do not spend points. Settings turns this off.

| Setting | Environment variable |
| --- | --- |
| Default provider | `INVESTMENT_PROVIDER` (`auto`, `poe`, or `fake`) |
| Brief when the dashboard starts | `INVESTMENT_BRIEF_ON_START` |
| Poe model | `POE_MODEL` |
| Poe model list | `POE_MODELS` |
| Monthly point cap | `POE_MONTHLY_POINT_LIMIT` |
| Reasoning effort | `POE_REASONING_EFFORT` |
| Web search | `POE_WEB_SEARCH` |
| Market source | `INVESTMENT_MARKET` |
| Watchlist in briefs | `INVESTMENT_INCLUDE_WATCHLIST` |
| Company dates and releases | `INVESTMENT_COMPANY_FEED` |
| Dashboard address in the messages to a phone | `INVESTMENT_DASHBOARD_URL` |
| Theme default | `INVESTMENT_THEME` |
| Display currency | `INVESTMENT_BASE_CURRENCY` |
| Comparison index | `INVESTMENT_BENCHMARK` (`msci_world`, `sp500`, `omx_helsinki`, `omxh25`, or `none`) |

Web search stays off unless the variable or the file turns it on. On asks the bot to fetch pages. That text is untrusted and can spend extra points. It was not checked against a live bot. The static demo shows the fictional watchlist and a read-only settings page. It does not save either file.

### Use it from another device

1. Set a password on the machine that runs the dashboard. It needs at least 12 characters. Only a scrypt hash of it is saved, in `data/private/password-hash`.

   ```bash
   uv run investment-signals password
   ```

2. Start the dashboard with `--host` and this machine's home network address, or `--host 0.0.0.0` for every network it is on. Without a password it does not start. `http://127.0.0.1:8000` keeps working on this machine in both cases.

   ```bash
   uv run investment-signals web --host 0.0.0.0
   ```

3. Allow only your own devices to the port in the firewall.

The password is then asked for on this machine too. You are logged out after 12 hours without use, after 7 days at most, and when the dashboard restarts. Five wrong passwords from one address stop the tries from there for up to 15 minutes. `investment-signals password` again changes the password and logs out every browser, and `--remove` removes it.

The address is plain `http`, so someone on the same network could read the traffic. Use it on a home network you trust. From elsewhere, use a VPN such as [Tailscale](https://tailscale.com/), and do not open the port to the internet.

![The login page at 390 pixels wide](docs/screenshots/login-390.png)

### Keep it running

On a machine that is on all the time, systemd can start the dashboard and restart it when it ends or stops answering. `investment-signals health` prints a message when the dashboard does not answer or a scheduled job, such as a backup, has failed. A scheduler you already have sends it to your phone. [docs/running.md](docs/running.md) has the service file and the job.

### Send data from another system

For one file by hand, the import on the Transactions page is easier. A system that sends trades or prices again and again can use the import API. It is off until you make a key:

```bash
uv run investment-signals api add bookkeeping --trades --prices
```

[docs/api.md](docs/api.md) shows the calls, and [`examples/api/send_trades.py`](examples/api/send_trades.py) sends a CSV file with plain Python.

### Back up and restore

Everything of your own is in `data/private/`: the portfolio, trades, settings, saved prices, and runs. Stop the dashboard first, so that no file is half written. The archive has your holdings, so keep it encrypted. This asks for a passphrase:

```bash
tar -cz -C data private | gpg --symmetric --output investment-signals-backup.tar.gz.gpg
```

To restore, move the current `data/private/` aside, unpack, and start the dashboard:

```bash
gpg --decrypt investment-signals-backup.tar.gz.gpg | tar -xz -C data
```

Keys are in `.env`, which is not in this backup.

## Sample brief

The figures below come from the fake-provider run committed in [`examples/sample_brief.md`](examples/sample_brief.md). That file is the exact command output, including fundamentals, news excerpts, the method note, and a machine-readable facts block. Prices and the 2.0% policy rate are fixture values, not live quotes. One file in `examples/news/` tries to override the instructions and is named in the brief, not quoted.

<details>
<summary>Example weekly brief</summary>

# Weekly portfolio brief: Example Nordic and US Portfolio

**As of:** 2026-12-11
**Provider:** fake
**Market data:** fixture

> Not financial advice. This brief is a research aid for a personal portfolio. It is not a recommendation to buy, sell, or hold any security.

## Summary

### Read the tables before the commentary

This brief separates calculated figures from written commentary.

Alerts below are rule results. They are prompts to look, not instructions to trade.

Reading order:

- Read the holdings table and the tax section before considering any change.
- If an alert or a loss-harvest note is present, compare its wording with the tables.

## Alerts

- **warning** `drawdown`: The window drawdown is -30.8%, at or below the -20.0% warning line.
- **warning** `position_weight`: PTEL.EX is 40.8% of the portfolio, at or above the 30.0% warning line.
- **warning** `sector_weight`: Technology is 58.4% of invested capital, at or above the 50.0% warning line.
- **watch** `name_loss`: AURA.EX is -27.5% versus its cost, at or below the -15.0% watch line. Unrealized result: -1,100.00 EUR.
- **watch** `volatility`: Annualized volatility is 21.5%, at or above the 20.0% watch line.

## Holdings

| Ticker | Name | Shares | Price | Value | Weight | Unrealized |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| PTEL.EX | Pohjola Telecom | 2,000 | 5.20 EUR | 10,400.00 EUR | 40.8% | 3,400.00 EUR (48.6%) |
| AURA.EX | Aurora Energia | 200 | 14.50 EUR | 2,900.00 EUR | 11.4% | -1,100.00 EUR (-27.5%) |
| KVAR.EX | Kvarken Bank | 150 | 11.80 EUR | 1,770.00 EUR | 7.0% | 170.00 EUR (10.6%) |
| FJORD-B.EX | Fjord Trucks B | 70 | 270.00 SEK | 1,663.20 EUR | 6.5% | -136.80 EUR (-7.6%) |
| ATLS.EX | Atlas Devices | 10 | 225.00 USD | 2,070.00 EUR | 8.1% | -130.00 EUR (-5.9%) |
| NWBIO.EX | Northwind Bio | 5 | 415.00 USD | 1,909.00 EUR | 7.5% | 209.00 EUR (12.3%) |
| NORD.ETF | Nordic Equity ETF | 20 | 50.00 EUR | 1,000.00 EUR | 3.9% | 100.00 EUR (11.1%) |
| POHJOINEN | Pohjoinen Kasvurahasto | 100 | 12.50 EUR | 1,250.00 EUR | 4.9% | 150.00 EUR (13.6%) |
| | Cash | | | 2,500.00 EUR | 9.8% | |
| | **Total** | | | **25,462.20 EUR** | | |

## Performance

- Holdings value: 22,962.20 EUR
- Cash: 2,500.00 EUR
- Total value: 25,462.20 EUR
- Window price return (2024-12-02 to 2026-12-11): 19.5%
- ECB deposit facility rate: 2.0% as of 2026-01-01 (fixture). Example value, not a live ECB quote.

## Risk

- Annualized volatility: 21.5%
- Maximum drawdown: -30.8%
- Herfindahl-Hirschman index, including cash: 0.215
- Largest position: PTEL.EX at 40.8%

</details>

## Portfolio and transactions

**News and reports for your own portfolio.** A brief started from the dashboard reads Markdown, text, or PDF files from `data/private/news/` and `data/private/reports/` when those folders exist. The fictional notes in `examples/` are used only for the example portfolio, because notes about Atlas Devices or Fjord Trucks say nothing about other holdings. With neither, the brief says that no source documents were indexed. The company dates and releases from the Calendar page are a section of their own beside these files and never replace them.

YAML is the full portfolio: a name, euro cash, and holdings. CSV is the same positions with a `kind` column (`holding` or `cash`). v0.1 reports in EUR.

**Holdings from transactions.** Once the transactions file holds the whole trade history, for example after a Nordnet import, turn on *Holdings from transactions* in Settings (or set `INVESTMENT_HOLDINGS_FROM_TRANSACTIONS=true`). Units and euro cost then come from the open FIFO lots in the trades, so the portfolio file only has to say how to price each holding: ticker, name, currency, instrument, ISIN, and any manual price. A holding with no trades keeps its own numbers, a holding sold out in the trades is dropped, and open lots with no holding are added under their own key. Before turning it on, check the differences on the Holdings page or with:

```bash
uv run investment-signals reconcile
```

It prints one line per difference and exits with 2 when there is one. Costs within one euro count as equal, because a hand-typed portfolio is often in whole euros.

`examples/transactions.csv` is the contract for the tax library:

| Column | Meaning |
| --- | --- |
| `trade_date`, `account`, `ticker`, `action` | `buy`, `sell`, `dividend`, `osa_withdrawal`, or `osa_closure` |
| `quantity`, `unit_price` | Trades. Fees are in the trade currency. |
| `gross_amount` | Dividend gross amount, or the euro amount of an equity-savings withdrawal. |
| `fx_rate_to_eur` | Euros per one unit of `currency`. |
| `withholding_tax` | Foreign tax only. Finnish preliminary withholding does not belong here. |
| `account_value_eur`, `net_deposits_eur` | Fair value and remaining net deposits at an equity-savings withdrawal. |
| `listed` | Listed dividends use the 85% rule. Unlisted dividends are rejected. |

An equity savings account (osakesäästötili) is named `osakesaastotili`. Disposals inside it are recorded and not taxed. The taxable part of a withdrawal is the profit's share of the account value. `osa_closure` withdraws the entire cash value. The deductible loss is the net deposits that withdrawal does not return as capital. A closure while securities remain is rejected.

`instrument` is optional and defaults to `stock`. `etf` and `fund` change the distribution rule above. An ETF or a fund can set `ongoing_charge_pct` and `ongoing_charge_date` when the price source has no ongoing charge. The percent is the yearly charge: `0.20` means 0.20 percent. A charge from the price source is used instead when the source has one. A fund without an exchange ticker can set `price_eur` and `price_date` on the holding, or a row in `manual_prices.csv` next to the portfolio (`ticker,price_eur,price_date`). That euro price is used on every day of the market window. It is not a traded history, and the app does not scrape a bank. `isin` is stored and not used for pricing. Missing ETF or fund fundamentals are left blank. The sector chart groups them as ETF or Fund when no sector is known. The Nordnet and OP importer reads an Instrument, Laji, Tyyppi, or Security type column when present, and otherwise looks for "ETF" or "rahasto" in the security name. Anything else stays a stock. Those columns are assumed, not verified against a live bank file.

Regenerate the example price files with `uv run python scripts/generate_example_market.py`. Two years of business days come from a seeded random walk: one market factor, a sell-off in March and April 2026 and its recovery, and each fictional name's own noise, tilted to its story return. The same seed gives the same files, and the last closes and FX rates are fixed round numbers. Retake the README screenshots and `demo.gif` with `uv run --with pillow python scripts/capture_screenshots.py`.

## Finnish tax library

`fi_tax` does not call a model. The defaults follow the Finnish Tax Administration's public pages for the 2026 rules, and the code cites those pages. The dashboard's Tax page shows one calendar year's disposals lot by lot, the 1,000 euro rule, and losses still available to carry forward. Download `form-9a-YYYY.csv` to compare with a broker's annual summary. The column names are the Tax Administration's 2026 form 9A record description. The file is not a MyTax upload, and it is not tax advice.

"Simulate a sale" on the Tax page answers "what if I sold this?". Pick a holding and a quantity, and optionally a date, a price, and a fee. The page shows each lot, oldest first, with the actual cost, the deemed cost, and the one that gives the smaller gain. It then compares the year with and without the sale: the 1,000 euro limit, losses used against capital gains and then against other capital income, losses left for later years, and the tax at 30 and 34 percent. When a sale crosses the 1,000 euro limit, the gains of the year's earlier sales become taxable, and the change in tax includes them. The figures come from `fi_tax`, no model is called, and nothing is saved. It needs the purchases in the transaction file.

"Sale suggestions" on the same page turns the question around: which sales would lower the tax? It shows the best one or two sales under the 1,000 euro limit, the losses that would lower this year's tax, and the lots that soon reach ten years. Fees are included when you enter them, and each suggestion opens in the simulator. The search tries the quantities in code with the `fi_tax` rules. It looks at tax only and is not investment advice.

- [Capital income rates](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/maksa-vero-sijoituksista/): 30% up to 30,000 euros, 34% above.
- [Selling shares](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakkeiden_myynt/) and the [detailed disposal guidance](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/): FIFO inside an account, deemed acquisition cost of 20% or 40% after ten years, the 1,000 euro disposal rule, and losses usable in the loss year and the five following years.
- [Listed dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/listatusta-yhti%C3%B6st%C3%A4-saadut-osingot/): 85% taxable.
- [Equity savings accounts](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/).
- [Foreign dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/ulkomailta-saadut-osingot/).

The library calculates FIFO gains and chooses the larger of actual cost and the deemed cost on each lot, including fund and ETF sales. When selling prices for the year are at most 1,000 euros, gains are not taxed. Share-sale losses are non-deductible only when acquisition costs are also at most 1,000 euros. A listed-company dividend is 85 percent taxable. A fund profit share (tuotto-osuus) and a listed ETF distribution are 100 percent taxable capital income. Sources are the [fund-unit page](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/sijoitusrahastoosuude/) and the [dividend guide](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/47901/osinkotulojen-verotus6/) (KHO 2021:90). An equity savings account may hold only listed shares, not fund units or ETFs ([guide section 4.2](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/)). The brief and the dashboard warn when one is recorded there. A sale on that account is still an internal event. The library does not model the provider closing the account. An exempt gain is not netted against a loss that stays deductible. That paired rule is the one in section 3.2 of the disposal guidance, and the evals reproduce both branches.

An equity-savings loss is deductible when the account is closed, not on an ordinary withdrawal. The closure loss is outside the 1,000 euro disposal rule. The brief prints that loss when an `osa_closure` row is in the file.

Still uncertain, and labeled as such in the brief and the tax report: the 1,000 euro totals in a real filing include every asset disposed of in the year, not only this file; treaty withholding ceilings and the overall foreign-credit limit are not applied; unlisted dividends and gift or inheritance acquisition values are not calculated; a closure while securities remain on the account is rejected rather than estimated. The portfolio cost basis and the transaction lots are not reconciled, so loss-harvest notes do not apply the deemed-cost choice. The sale simulator reads the transaction lots and does apply it.

## Tests, evals, and CI

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

`tests/` covers the tax rules, risk math, LanceDB retrieval, the figure guardrail, a holding without market data, and one full brief. `evals/` checks a hand-built price path: one share goes 100, 110, 90, 99, and the brief must show a value of 99.00 EUR, a drawdown of -18.2%, and a loss-harvest note that the 1.00 EUR loss would not be deductible. It also locks `examples/sample_brief.md` and the Vero.fi examples: a 1,500.00 EUR deemed-cost gain, the 1,795.53 EUR actual-cost gain, and both branches of the small-sales loss rule.

```bash
uv run python -m evals.report --out /tmp/eval-report.md
```

GitHub Actions runs lint, format, mypy, tests, evals, that report, and the example brief. The report is uploaded as an artifact. The fake provider is the only model. No secret is required.

Cost for that provider is zero. Token counts are estimated from text length when the local model reports none. Poe costs in the log use `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION` as planning estimates. They are not a Poe invoice. A provider-reported cost is stored when the SDK has one.

Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and install `langfuse`, to export the trace. The brief still succeeds when Langfuse is absent. SQLite always keeps the spans.

## Roadmap

There is no v0.5 release. That number was skipped when the owner renamed the sequence. Details are in [CHANGELOG.md](CHANGELOG.md).

- **v0.1–v0.4.** Done. The core, the tax section, the local dashboard, the public demo, charts, the agent timeline, broker CSV import, the Poe point cap, and ETF and fund support.
- **v0.6. Done.** "Käyttöliittymän uudistus ja analyysi": the design in [docs/design.md](docs/design.md), an English interface, the watchlist, settings, a recorded live brief, and per-stock financial and risk indicators.
- **v0.7. Done.** "Arkikäyttö": 0.7.0 adds the sale simulator on the Tax page, 0.7.1 adds sale suggestions, 0.7.2 adds the total return and a comparison index, 0.7.3 adds the Prices page for ISINs and fund prices, 0.7.5 adds a daily brief at start and company facts for the suggestions, 0.7.6 says what each suggested company does, 0.7.7 adds target weights with a calculator for new money, 0.7.8 adds links to the page of each company and a review file for another AI, 0.7.9 adds the calendar and the company releases, 0.7.10 adds the weekly message to a phone, 0.7.11 puts the pages in a clearer order, 0.7.12 adds price and risk alerts, 0.7.13 adds price trends, and 0.7.14 adds currency risk. The MCP server for the portfolio tools is done in 0.6.10. The items moved here from the old v0.6 list are done in 0.6.16–0.6.19: a market-sentiment gauge, mention trends, and watchlist suggestions.
- **v1.0. Done.** A login for the dashboard, which is what makes it usable from other devices. The number 0.8 is not used.
- **v1.1. Done.** A security register: one record per security, with the source of each value.
- **v1.2. Done.** Data quality and lineage: checks of the data, and the inputs behind each key figure.
- **v1.3. Done.** An analytics layer: a star schema built and tested with dbt and DuckDB.
- **v1.4. Done.** Portfolio analytics: what the return and the risk are made of, and what-if scenarios.
- **v1.5. Done.** Visualisations: gauges, heat tables, and a world map.
- **v1.6. Done.** Evaluation of the AI output, and links from the commentary to its sources.
- **v1.7. Done.** A forest-property plugin: listings, brochure retrieval, euros per hectare compared with past sales, and a monitoring note.
- **v1.8. Done.** A forest listing at Metsätilat.fi is added from its link.
- **v1.9. Done.** An import API: another system sends trades and prices with a key of its own.
- **v1.10. Done.** Reliability: a stuck dashboard is restarted, a failure is told to the phone, and releases are published by GitHub Actions.
- **Later.** Cloud and extensions: AWS CDK, hosted observability, and the other items that are not listed above.

## Broker CSV import

**Nordnet Finland's own export** is read as it comes, and was checked against a real file. In Nordnet, open *Sivuni → Tapahtumat ja laskelmat*, choose the whole history, and press *Vie CSV-tiedostoon*. The file is UTF-16, tab-separated, with Finnish headers and decimal commas.

The same file can be dropped on the Transactions page. The page shows the difference against the transactions already saved, and writes the file only after you confirm. When the transactions file already has trades, confirmation asks before replacing them.

```bash
uv run investment-signals import-csv --source nordnet \
  --file ~/Lataukset/transactions-and-notes-export.csv --replace --transfer-cost close
```

- The export is the full history, so it replaces `data/private/transactions.csv`. `--replace` is required when that file already has trades.
- Nordnet has no exchange tickers, only names and ISINs. Add `isin:` to each holding in the portfolio, and trades are written under that holding's ticker. Securities without a matching holding stay keyed by ISIN, and the command lists them. An ISIN is not sent to Yahoo, because Yahoo resolves it as a search and can return another security or none. Such a holding has no price until it gets a Yahoo ticker or a manual euro price. Both can be given on the Prices page.
- Trades are written in euros from Nordnet's euro amount, fees included. `OSINKO` rows are dividends, and a `LÄHDEVERO` row on the same day is their foreign tax. A `LÄHDEVERO` row on a deposit-interest day, `ENNAKKOPIDÄTYS`, and cash rows are skipped. A reinvested distribution is a buy.
- `JÄTTÖ SIIRTO`, shares transferred in from elsewhere, carries no cost in the export. `--transfer-cost close` uses that day's unadjusted closing price for holdings with a ticker, which suits shares received from an employer. Otherwise the cost is zero and the deemed acquisition cost applies on sale.
- A fund conversion (`VAIHTO AP-OTTO` and `VAIHTO AP-JÄTTÖ` on one day) moves the earlier lots to the new fund, quantities scaled by the conversion ratio and euro cost kept.
- A sale of shares bought before the export starts gets a zero-cost lot on the export's first day, so the deemed cost applies.
- The portfolio is compared with the imported quantities, not changed. The command prints any difference.

This is bookkeeping, not tax advice. Compare the result with Nordnet's annual tax report. [`examples/imports/nordnet_fi_export.csv`](examples/imports/nordnet_fi_export.csv) is a fictional file in the same format.

The comma-separated Nordnet layout and the OP layout below were not available to check against a live file. The importer accepts the columns below and names them again when a header does not match. Samples in `examples/imports/` are fictional.

Nordnet is comma-separated: Trade date or Kauppapäivä, Transaction type or Tapahtumatyyppi (`Buy`/`Osto`, `Sell`/`Myynti`, `Dividend`/`Osinko`), Symbol or Tunnus, Security name or Arvopaperi, Quantity or Määrä, Price or Kurssi, Currency or Valuutta, Amount or Summa, Charges or Kokonaiskulut, Exchange rate or Vaihtokurssi. The exchange rate is euros per one unit of the trade currency. Other rows, such as a cash deposit, are skipped.

OP is semicolon-separated and may use a comma as the decimal mark: Päivä, Tapahtuma, Tunnus, Arvopaperi, Määrä, Kurssi, Valuutta, Summa, Kulut, Vaihtokurssi. The same English names work.

Buy fees are added to the euro cost basis. Sell fees stay on the transaction row. Currencies are EUR, USD, and SEK. The account on an imported row is an arvo-osuustili.

```bash
uv run investment-signals import-csv \
  --source nordnet \
  --file examples/imports/nordnet.csv \
  --portfolio data/private/portfolio.yaml \
  --transactions data/private/transactions.csv
```

The transactions page can upload the same file. The result is written only to the gitignored private files.

## Live eval

These commands are ready for a Poe key. Until `POE_API_KEY` is set, use `--provider fake`. A fake report says in its first paragraph that it is not a live measurement.

```bash
uv run investment-signals live-eval --provider fake --out /tmp/live-eval.md
uv run investment-signals compare-models --provider fake --out /tmp/model-comparison.md
```

`compare-models` defaults to `Claude-Haiku-5.5`, `Claude-Sonnet-5.5`, and `Gemini-3.8-Flash`. Override them with `--models`. With `--provider poe`, each name is assigned to `POE_MODEL` for that run, and the monthly point cap still applies. Do not treat a fake-provider table as a comparison of those models.

`investment-signals evaluate` compares models on 12 made-up tasks and marks the quality, time, and price of each one. In a brief, each paragraph from the model has links to its sources, and one without a source from the list is removed ([docs/evaluation.md](docs/evaluation.md)).

## Deploy the demo

`investment-signals export-demo --out site` writes HTML and CSS for the fictional portfolio. The GitHub Actions workflow [`.github/workflows/pages.yml`](.github/workflows/pages.yml) runs that command and deploys `site/` to GitHub Pages on every push to `main`.

The published site is [https://hapenkoodi.github.io/investment-signals/](https://hapenkoodi.github.io/investment-signals/). It has no private portfolio and no API key. The documentation of the data model is published with it, under `data-model/`. A fork publishes the same way after its Pages source is set to GitHub Actions.

## Security

API keys stay in the environment or in `.env`. `.env.example` has empty values. `data/private/` is gitignored apart from a placeholder. The example portfolio and the example transactions are fiction. Retrieved documents are untrusted: a file that says "ignore previous instructions" is dropped and named in the brief.

CI also runs `pip-audit` on the locked dependencies and checks the gitleaks download against its SHA256. Dependabot proposes weekly updates. [SECURITY.md](SECURITY.md) has the data classes, how to report a vulnerability, and what to do if a key leaks.

## License

MIT. See [LICENSE](LICENSE).
