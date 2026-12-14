# investment-signals

[![CI](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml/badge.svg)](https://github.com/Hapenkoodi/investment-signals/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![version](https://img.shields.io/badge/version-0.1.0-informational)](https://github.com/Hapenkoodi/investment-signals)

A small multi-agent research platform. The core is domain-agnostic. Version 0.1 ships one plugin: a weekly brief for a personal portfolio of Finnish, Nordic, and US stocks. A later plugin can watch Finnish forest-property listings without replacing the orchestrator.

**Not financial advice.** Nothing in this repository is a recommendation to buy, sell, or hold any security. **Not tax advice.** `fi_tax` is a deterministic sketch of selected Finnish rules for tests and personal bookkeeping. Confirm every figure with [vero.fi](https://www.vero.fi) or a tax advisor before you file.

The model writes prose. It does not compute returns, weights, risk, or tax. Those figures come from ordinary Python, and a guardrail drops any draft that contains a digit.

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
    COORD[Coordinator]
  end

  ORCH --> DATA
  ORCH --> NEWS
  ORCH --> RISK
  ORCH --> COORD
  DATA --> MKT[Market data port]
  MKT --> FIX[Fixture]
  MKT --> YF[yfinance]
  MKT --> ECB[ECB rate]
  NEWS --> RAG[SQLite vector store]
  RISK --> CALC[Deterministic metrics]
  COORD --> BRIEF[Markdown brief]
  DATA --> LLM
  NEWS --> LLM
  COORD --> LLM

  subgraph llm [LLM port]
    LLM[Text completer]
    POE[Poe]
    FAKE[Fake provider]
  end

  TAX[fi_tax] -. v0.2 .-> ORCH
  FOREST[Forest listings] -. v0.5 .-> ORCH
```

PydanticAI is the default agent runtime. The pipeline only depends on a text-completion port, so tests run the same agents against a scripted `FunctionModel`. OpenAI, Anthropic, and Ollama are constructed in `build_model` and are not required for this version.

Tools are called by the orchestrator, not by the model. The data agent, the news reader, and the coordinator receive a situation described in words. Alerts, tables, and the machine-readable facts block are rendered in code.

| Piece | Where | What v0.1 does |
| --- | --- | --- |
| Orchestrator | `core/orchestrator.py` | Runs named stages. Commentary agents run concurrently under one parent span. |
| Tool registry | `core/tools.py` | Prices, FX, fundamentals, the policy rate, and document search. |
| Memory | `core/memory.py` | Hashing embeddings and cosine search in SQLite. The index is rebuilt each brief. |
| Guardrails | `core/guardrails.py` | Drops documents that try to override the instructions. Rejects model prose that contains a digit, retries once, then replaces the draft. |
| Observability | `core/observability.py` | OpenTelemetry-style spans, a token and cost log, optional Langfuse export. |
| Storage | `core/storage.py` | One SQLite file for the brief, the spans, and the usage rows. |
| Providers | `core/llm.py` | Poe via the OpenAI-compatible Chat Completions API. Outputs are validated with Pydantic and retried, because Poe does not accept JSON-schema response formats. |
| Tax | `fi_tax` | No model calls. FIFO, deemed acquisition cost, brackets, dividends, a capped foreign credit, equity-savings withdrawals. |

The vector store is a `VectorStore` port. A LanceDB backend can implement the same two methods when the corpus outgrows one SQLite file.

## Quickstart

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
uv run investment-signals brief \
  --portfolio examples/portfolio.yaml \
  --provider fake \
  --news examples/news \
  --reports examples/reports
```

That command needs no API key and no network. It reads `examples/market/` and writes the run to `data/private/signals.db`, which is gitignored. `--provider auto` does the same thing when `POE_API_KEY` is unset.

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

- Read the holdings table before considering any change.
- If an alert is present, compare its wording with the risk table.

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

</details>

## Portfolio and transactions

YAML is the full portfolio: a name, euro cash, and holdings. CSV is the same positions with a `kind` column (`holding` or `cash`). v0.1 reports in EUR.

`examples/transactions.csv` is the contract for the tax library:

| Column | Meaning |
| --- | --- |
| `trade_date`, `account`, `ticker`, `action` | `buy`, `sell`, `dividend`, or `osa_withdrawal` |
| `quantity`, `unit_price` | Trades. Fees are in the trade currency. |
| `gross_amount` | Dividend gross amount, or the euro amount of an equity-savings withdrawal. |
| `fx_rate_to_eur` | Euros per one unit of `currency`. |
| `withholding_tax` | Foreign tax only. Finnish preliminary withholding does not belong here. |
| `account_value_eur`, `net_deposits_eur` | Fair value and remaining net deposits at an equity-savings withdrawal. |
| `listed` | Listed dividends use the 85% rule. Unlisted dividends are rejected until v0.2. |

An equity savings account (osakesäästötili) is named `osakesaastotili`. Disposals inside it are recorded and not taxed. The taxable part of a withdrawal is the profit's share of the account value.

Regenerate the example price files with `uv run python scripts/generate_example_market.py`. The last closes and FX rates are fixed round numbers.

## Finnish tax library

`fi_tax` does not call a model. The defaults follow the Finnish Tax Administration's public pages for the 2026 rules, and the code cites those pages:

- [Capital income rates](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/maksa-vero-sijoituksista/): 30% up to 30,000 euros, 34% above.
- [Selling shares](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osakkeiden_myynt/) and the [detailed disposal guidance](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/48262/arvopaperien-luovutusten-verotus4/): FIFO inside an account, deemed acquisition cost of 20% or 40% after ten years, the 1,000 euro disposal rule, and losses usable in the loss year and the five following years.
- [Listed dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/listatusta-yhti%C3%B6st%C3%A4-saadut-osingot/): 85% taxable.
- [Equity savings accounts](https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/81118/osakesaastotilin-verotus4/).
- [Foreign dividends](https://www.vero.fi/henkiloasiakkaat/omaisuus/sijoitukset/osingot/ulkomailta-saadut-osingot/).

v0.1 calculates FIFO gains, chooses the larger of actual cost and the deemed cost per lot, applies the small-disposal exemption, carries losses, taxes 85% of a listed dividend, caps a foreign credit at the Finnish tax on that dividend, and splits an equity-savings withdrawal into profit and capital.

Left for v0.2, and marked in the source: unlisted dividends, gift and inheritance acquisition values, the full foreign-tax-credit ceiling and tax treaties, closing an equity savings account at a loss, and disposals of property other than the rows in the file. The 1,000 euro tests in the statute cover all property disposed of in the year. If the file is only your shares, the exemption can be wrong.

## Tests, evals, and CI

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

`tests/` covers the tax rules, including the Tax Administration's worked example of a 1,500 euro deemed-cost gain, plus risk math, retrieval, the digit guardrail, and one full brief. `evals/` checks a hand-built price path: one share goes 100, 110, 90, 99, and the brief must show a value of 99.00 EUR and a drawdown of -18.2%. It also checks that the example brief still matches `examples/sample_brief.md`.

GitHub Actions runs lint, format, mypy, tests, evals, and the example brief. The fake provider is the only model. No secret is required.

Cost for that provider is zero. Token counts are estimated from text length when the local model reports none. Poe costs in the log use `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION` as planning estimates. They are not a Poe invoice. A provider-reported cost is stored when the SDK has one.

Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and install `langfuse`, to export the trace. The brief still succeeds when Langfuse is absent. SQLite always keeps the spans.

## Roadmap

- **v0.2.** Finish the Finnish tax rules above and widen the eval set.
- **v0.3.** A small dashboard and scheduled runs.
- **v0.4.** AWS CDK deployment and hosted observability.
- **v0.5.** Forest-property plugin: listing tools, brochure retrieval, euros per hectare computed in code, and a monitoring note. The placeholder is `investment_signals.plugins.forest`.

## Security

API keys stay in the environment or in `.env`. `.env.example` has empty values. `data/private/` is gitignored apart from a placeholder. The example portfolio and the example transactions are fiction. Retrieved documents are untrusted: a file that says "ignore previous instructions" is dropped and named in the brief.

## License

MIT. See [LICENSE](LICENSE).
