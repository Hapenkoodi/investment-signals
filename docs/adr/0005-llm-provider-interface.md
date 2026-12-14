# 0005. LLM provider behind an interface, defaulting to Poe

## Status

Accepted

## Context

Development and a reviewer's machine need a live model. CI needs a run with no API key and no network. The brief flow should not change when the provider changes.

## Decision

Agents call `TextCompleter` in `src/investment_signals/core/interfaces.py`. The default live provider is Poe: `https://api.poe.com/v1`, `POE_API_KEY`, and the Chat Completions API. The default bot name is `Claude-Haiku-5.5`. Poe does not accept JSON-schema response formats, so the client asks for text, validates the JSON with Pydantic, and retries. Every Poe request sends `extra_body.web_search` false, and `extra_body.reasoning_effort` from `POE_REASONING_EFFORT` (default `low`) unless that variable is empty. Those two fields were not verified against a live bot when they were added. CI and the default local run use the fake provider, a scripted `FunctionModel`. `build_model` can construct OpenAI, Anthropic, and Ollama clients; this version does not require them.

## Consequences

Switching provider does not change the stages. The fake provider is priced at zero in `core/observability.py`. Poe costs in the log use `POE_INPUT_USD_PER_MILLION` and `POE_OUTPUT_USD_PER_MILLION` as planning estimates, not an invoice. A measured cost per brief, a real-model eval pass rate, and a model comparison wait for the first live run in v0.4.
