# investment-signals

[![CI](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml/badge.svg)](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![version](https://img.shields.io/badge/version-0.3.0-informational)](https://github.com/Hapenkoodi/investment-signals)

A small multi-agent research platform. The core is domain-agnostic. Version 0.3 adds a local dashboard for a personal portfolio of Finnish, Nordic, and US stocks. The brief and the tax section are still computed in code. A later plugin can watch Finnish forest-property listings without replacing the orchestrator.

**Not financial advice.** Nothing in this repository is a recommendation to buy, sell, or hold any security. **Not tax advice.** `fi_tax` is a deterministic sketch of selected Finnish rules for tests and personal bookkeeping. Confirm every figure with [vero.fi](https://www.vero.fi) or a tax advisor before you file.

The model writes prose. It does not compute returns, weights, risk, or tax. Those figures come from ordinary Python, and a guardrail drops any draft that contains a digit.

## What this project demonstrates

| Skill | Where it shows up |
| --- | --- |
| Agent orchestration | [`core/orchestrator.py`](src/investment_signals/core/orchestrator.py) runs named stages. Commentary runs concurrently under one parent span. [`tests/test_core.py`](tests/test_core.py) checks that nesting. Introduced in [PR #1](https://github.com/Hapenkoodi/investment-signals/pull/1). |
| Evals | [`evals/test_golden_brief.py`](evals/test_golden_brief.py) locks a hand-built price path and `examples/sample_brief.md`. [`evals/test_vero_examples.py`](evals/test_vero_examples.py) locks the Vero.fi examples. CI uploads `python -m evals.report`. Expanded in [PR #2](https://github.com/Hapenkoodi/investment-signals/pull/2). |
| Guardrails (no-digits rule) | [`core/guardrails.py`](src/investment_signals/core/guardrails.py) retries a draft that contains a digit, then replaces it. Covered by `test_a_digit_in_the_draft_is_replaced` in [`evals/test_guardrails.py`](evals/test_guardrails.py) and by `test_digit_guardrail_retries_then_replaces` in [`tests/test_core.py`](tests/test_core.py). |
| Prompt-injection defence | The same module drops a document that tries to override the instructions. [`examples/news/prompt_injection.txt`](examples/news/prompt_injection.txt) is named in the brief and not quoted. `test_example_brief_uses_tools_and_rejects_the_injection` in [`tests/test_brief.py`](tests/test_brief.py) and `test_injection_samples_are_caught_and_ordinary_notes_are_not` in [`evals/test_guardrails.py`](evals/test_guardrails.py). |
| Cost tracking | [`core/observability.py`](src/investment_signals/core/observability.py) records tokens and a USD cost on each run. [`core/storage.py`](src/investment_signals/core/storage.py) keeps the spans and the usage rows in SQLite. The dashboard lists them. The fake provider is priced at zero. Poe prices in the log are planning estimates, not an invoice. |
| Testing and CI (unit, golden, end to end) | [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs lint, format, mypy, `pytest tests`, `pytest evals`, the eval report, and the example brief. [`tests/test_web_api.py`](tests/test_web_api.py) covers the dashboard API. [`tests/test_web_ui.py`](tests/test_web_ui.py) is the Playwright walk-through with the fake provider, added in [PR #3](https://github.com/Hapenkoodi/investment-signals/pull/3). |
| Plugin architecture | [`plugins/base.py`](src/investment_signals/plugins/base.py) is the port. [`plugins/registry.py`](src/investment_signals/plugins/registry.py) lists `investing` as ready and `forest` as planned. The CLI command `investment-signals plugins` prints that list. |
| Deterministic Finnish tax logic | [`src/fi_tax/`](src/fi_tax/) does not call a model. [`tests/test_fi_tax.py`](tests/test_fi_tax.py) and [`evals/test_vero_examples.py`](evals/test_vero_examples.py) cover FIFO, the deemed acquisition cost, the paired 1,000 euro rule, dividends, and equity-savings closure. Wired into the brief in [PR #2](https://github.com/Hapenkoodi/investment-signals/pull/2). |
| Local-first privacy | `data/private/` is gitignored. The example files are fiction. `investment-signals web` binds to `127.0.0.1` only. See [ADR 0004](docs/adr/0004-local-data-and-localhost-dashboard.md) and [PR #3](https://github.com/Hapenkoodi/investment-signals/pull/3). |

## How this was built

AI coding agents developed this repository from written specifications. Each version was delivered as a pull request, and CI ran lint, types, tests, and evals on that pull request. The repository owner acted as product owner and architect: requirements, review, and the decisions in [`docs/adr/`](docs/adr/). Agents also wrote tests and evals, and were used in review.

The versions so far are [PR #1](https://github.com/Hapenkoodi/investment-signals/pull/1) (merged), [PR #2](https://github.com/Hapenkoodi/investment-signals/pull/2), and [PR #3](https://github.com/Hapenkoodi/investment-signals/pull/3).

## Metrics

Counts below are from this tree. `uv run pytest --collect-only` collects **51** tests: **44** under `tests/` and **7** under `evals/`. CI runs those two directories as separate steps. The badge at the top of this file is the GitHub Actions status for [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

| Metric | Status |
| --- | --- |
| Tests collected by `uv run pytest` | 51 (44 in `tests/`, 7 in `evals/`) |
| CI | The badge above |
| Cost per brief with a live model | Coming in v0.4 (first live run) |
| Eval pass rate with a real model | Coming in v0.4 (first live run) |
| Model comparison | Coming in v0.4 (first live run) |

The fake provider used in CI is priced at zero in code. That is not a measured live-model cost. Poe amounts in the run log are planning estimates from environment variables.

## Decisions

- [0001. The LLM never computes numbers](docs/adr/0001-llm-never-computes-numbers.md)
- [0002. Domain-agnostic core plus plugins](docs/adr/0002-core-plus-plugins.md)
- [0003. PydanticAI plus a thin asyncio orchestrator](docs/adr/0003-pydanticai-and-asyncio.md)
- [0004. Local data and a localhost dashboard](docs/adr/0004-local-data-and-localhost-dashboard.md)
- [0005. LLM provider behind an interface, defaulting to Poe](docs/adr/0005-llm-provider-interface.md)
- [0006. Deterministic fi_tax, and no tax advice](docs/adr/0006-deterministic-fi-tax.md)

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

  FOREST[Forest listings] -. v0.5 .-> ORCH
```

PydanticAI is the default agent runtime. The pipeline only depends on a text-completion port, so tests run the same agents against a scripted `FunctionModel`. OpenAI, Anthropic, and Ollama are constructed in `build_model` and are not required for this version.

Tools are called by the orchestrator, not by the model. The data agent, the news reader, and the coordinator receive a situation described in words. Alerts, tables, and the machine-readable facts block are rendered in code.

| Piece | Where | What it does |
| --- | --- | --- |
| Orchestrator | `core/orchestrator.py` | Runs named stages. Commentary agents run concurrently under one parent span. |
| Tool registry | `core/tools.py` | Prices, FX, fundamentals, the policy rate, and document search. |
| Memory | `core/memory.py` | LanceDB search. CI uses a hashing embedder, not a Poe embedding call. A SQLite store implements the same port. |
| Guardrails | `core/guardrails.py` | Drops documents that try to override the instructions. Rejects model prose that contains a digit, retries once, then replaces the draft. |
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

`POE_MODEL` selects the Poe bot name. The default is `Claude-Sonnet-4.5`. The base URL is `https://api.poe.com/v1`. `--market yfinance` also tries the ECB deposit facility rate and continues if that request fails.

A private portfolio belongs in `data/private/`. The committed files in `examples/` are fictional.

```bash
uv run investment-signals tax-estimate --transactions examples/transactions.csv
uv run investment-signals plugins
```

`plugins` lists `investing` as ready and `forest` as planned.

## Local dashboard

The web UI listens on localhost only. It is not a public deployment. On first start it copies the fictional examples into `data/private/` if those files are missing. Later edits stay in that gitignored folder.

```bash
uv run investment-signals web
```

Open `http://127.0.0.1:8000`. The interface is in Finnish. Choose Fake to run without an API key. Poe is listed only when `POE_API_KEY` is set; otherwise the option is disabled and the page says why.

![Dashboard with holdings, tax estimate, and harvest notes](docs/screenshots/dashboard.png)

![Holdings editor](docs/screenshots/holdings.png)

![A finished brief](docs/screenshots/brief.png)

The dashboard shows live values, gain and loss, weights, the tax estimate, small-sales headroom, and harvest notes. The latest brief is rendered underneath, and the run table shows token counts and cost from SQLite. A new run reports the stage it is on, then opens the finished brief and its spans.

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

## Holdings

| Ticker | Name | Shares | Price | Value | Weight | Unrealized |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| NOKIA.HE | Nokia | 2,000 | 5.20 EUR | 10,400.00 EUR | 44.8% | 3,400.00 EUR (48.6%) |
| FORTUM.HE | Fortum | 200 | 14.50 EUR | 2,900.00 EUR | 12.5% | -1,100.00 EUR (-27.5%) |
| NDA-FI.HE | Nordea Bank | 150 | 11.80 EUR | 1,770.00 EUR | 7.6% | 170.00 EUR (10.6%) |
| VOLV-B.ST | Volvo B | 70 | 270.00 SEK | 1,663.20 EUR | 7.2% | -136.80 EUR (-7.6%) |
| AAPL | Apple | 10 | 225.00 USD | 2,070.00 EUR | 8.9% | -130.00 EUR (-5.9%) |
| MSFT | Microsoft | 5 | 415.00 USD | 1,909.00 EUR | 8.2% | 209.00 EUR (12.3%) |
| | Cash | | | 2,500.00 EUR | 10.8% | |
| | **Total** | | | **23,212.20 EUR** | | |

## Performance

- Holdings value: 20,712.20 EUR
- Cash: 2,500.00 EUR
- Total value: 23,212.20 EUR
- Window price return (2026-09-01 to 2026-12-11): 6.1%
- ECB deposit facility rate: 2.0% as of 2026-01-01 (fixture). Example value, not a live ECB quote.

## Risk

- Annualized volatility: 9.1%
- Maximum drawdown: -9.7%
- Herfindahl-Hirschman index, including cash: 0.254
- Largest position: NOKIA.HE at 44.8%

## Alerts

- **warning** `position_weight`: NOKIA.HE is 44.8% of the portfolio, at or above the 30.0% warning line.
- **warning** `sector_weight`: Technology is 69.4% of invested capital, at or above the 50.0% warning line.
- **watch** `name_loss`: FORTUM.HE is -27.5% versus its cost, at or below the -15.0% watch line. Unrealized result: -1,100.00 EUR.

## Tax

For 2026 the example ledger shows realized gains of 316.00 EUR and realized losses of 246.82 EUR. Taxable capital income is 294.48 EUR. Estimated tax is 88.34 EUR at 30 percent, minus a 2.70 EUR foreign credit, so 85.64 EUR after the credit. Nothing falls in the 34 percent bracket. Selling prices in the file are 1,425.00 EUR, so the 1,000 EUR small-sales headroom is 0.00 EUR.

The Nokia lot bought in 2010 uses the 40 percent deemed acquisition cost (200.00 EUR) because it is larger than the actual cost (51.00 EUR). The 2025 Nokia lot and the Apple sale use actual cost. Fortum, Volvo, and Apple are below the portfolio cost basis. A sale at the latest price would not be blocked by the paired 1,000 euro rule, because the year's selling prices are already above that amount. Those notes are not recommendations to sell. The full section, including the limitations, is in the committed file.

</details>

## Portfolio and transactions

YAML is the full portfolio: a name, euro cash, and holdings. CSV is the same positions with a `kind` column (`holding` or `cash`). v0.1 reports in EUR.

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

Regenerate the example price files with `uv run python scripts/generate_example_market.py`. The last closes and FX rates are fixed round numbers.

## Finnish tax library

`fi_tax` does not call a model. The defaults follow the Finnish Tax Administration's public pages for the 2026 rules, and the code cites those pages:

- [Capital income rates](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/maksa-vero-sijoituksista/): 30% up to 30,000 euros, 34% above.
- [Selling shares](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakkeiden_myynt/) and the [detailed disposal guidance](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/): FIFO inside an account, deemed acquisition cost of 20% or 40% after ten years, the 1,000 euro disposal rule, and losses usable in the loss year and the five following years.
- [Listed dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/listatusta-yhti%C3%B6st%C3%A4-saadut-osingot/): 85% taxable.
- [Equity savings accounts](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/).
- [Foreign dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/ulkomailta-saadut-osingot/).

The library calculates FIFO gains and chooses the larger of actual cost and the deemed cost on each lot. When selling prices for the year are at most 1,000 euros, gains are not taxed. Share-sale losses are non-deductible only when acquisition costs are also at most 1,000 euros. An exempt gain is not netted against a loss that stays deductible. That paired rule is the one in section 3.2 of the disposal guidance, and the evals reproduce both branches.

An equity-savings loss is deductible when the account is closed, not on an ordinary withdrawal. The closure loss is outside the 1,000 euro disposal rule. The brief prints that loss when an `osa_closure` row is in the file.

Still uncertain, and labeled as such in the brief and the tax report: the 1,000 euro totals in a real filing include every asset disposed of in the year, not only this file; treaty withholding ceilings and the overall foreign-credit limit are not applied; unlisted dividends and gift or inheritance acquisition values are not calculated; a closure while securities remain on the account is rejected rather than estimated. The portfolio cost basis and the transaction lots are not reconciled, so loss-harvest notes do not apply the deemed-cost choice.

## Tests, evals, and CI

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

`tests/` covers the tax rules, risk math, LanceDB retrieval, the digit guardrail, and one full brief. `evals/` checks a hand-built price path: one share goes 100, 110, 90, 99, and the brief must show a value of 99.00 EUR, a drawdown of -18.2%, and a loss-harvest note that the 1.00 EUR loss would not be deductible. It also locks `examples/sample_brief.md` and the Vero.fi examples: a 1,500.00 EUR deemed-cost gain, the 1,795.53 EUR actual-cost gain, and both branches of the small-sales loss rule.

```bash
uv run python -m evals.report --out /tmp/eval-report.md
```

GitHub Actions runs lint, format, mypy, tests, evals, that report, and the example brief. The report is uploaded as an artifact. The fake provider is the only model. No secret is required.

Cost for that provider is zero. Token counts are estimated from text length when the local model reports none. Poe costs in the log use `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION` as planning estimates. They are not a Poe invoice. A provider-reported cost is stored when the SDK has one.

Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and install `langfuse`, to export the trace. The brief still succeeds when Langfuse is absent. SQLite always keeps the spans.

## Roadmap

- **v0.2.** The brief includes the tax section, LanceDB retrieval, and the expanded eval report.
- **v0.3.** This version. A local dashboard to view the portfolio, edit holdings and transactions, and start a brief. Scheduled runs are still ahead.
- **v0.4.** AWS CDK deployment and hosted observability, including the first live run: cost per brief, an eval pass rate with a real model, and a model comparison. There is no public deployment in this version. A later public page would be a static demo of the fictional examples, as in [ADR 0004](docs/adr/0004-local-data-and-localhost-dashboard.md).
- **v0.5.** An MCP server for the portfolio tools, and the forest-property plugin: listing tools, brochure retrieval, euros per hectare computed in code, and a monitoring note. The forest placeholder is `investment_signals.plugins.forest`.

## Security

API keys stay in the environment or in `.env`. `.env.example` has empty values. `data/private/` is gitignored apart from a placeholder. The example portfolio and the example transactions are fiction. Retrieved documents are untrusted: a file that says "ignore previous instructions" is dropped and named in the brief.

## License

MIT. See [LICENSE](LICENSE).
