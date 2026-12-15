"""Model access behind a text-completion port.

Poe's OpenAI-compatible API does not accept JSON-schema response formats, so
this module asks a PydanticAI agent for text and validates the JSON with
Pydantic, retrying on failure. The same agent definition runs in CI against a
scripted ``FunctionModel``, which costs nothing and needs no key.

OpenAI, Anthropic, and Ollama are constructed in ``build_model`` so a later
change is one branch, not a new orchestration path.
"""

import inspect
import json
import os
from typing import Any

# The fake provider is the default in CI. Skip the framework's startup banner
# and its daily version check so a brief's stderr stays a cost line.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

from pydantic import BaseModel, ValidationError

from investment_signals.core.interfaces import Completion, TextCompleter
from investment_signals.core.observability import UsageEvent, price_usage


class ProviderError(Exception):
    """The requested model provider cannot be constructed."""


class OutputError(Exception):
    """The model did not return valid JSON for the requested schema."""


class ScriptLibrary:
    """Canned JSON drafts for the fake provider, keyed by ``AGENT_ID``."""

    def __init__(self) -> None:
        self._payloads: dict[str, str] = {}

    def add(self, agent_id: str, payload: BaseModel) -> None:
        self._payloads[agent_id] = payload.model_dump_json()

    def __call__(self, messages: list[Any], info: Any) -> Any:
        del info
        text = _flatten(messages)
        matches = [key for key in self._payloads if f"AGENT_ID: {key}" in text]
        if not matches:
            raise RuntimeError("no scripted draft matched an AGENT_ID in the prompt")
        # The longest id wins, so "news_reader:empty" beats "news_reader".
        agent_id = max(matches, key=len)
        from pydantic_ai.messages import ModelResponse, TextPart

        return ModelResponse(parts=[TextPart(self._payloads[agent_id])])


class PydanticAICompleter:
    """Run a PydanticAI agent and return plain text plus token usage."""

    def __init__(self, model: Any, model_settings: dict[str, Any] | None = None) -> None:
        self.model = model
        self.model_settings = model_settings

    async def complete(self, *, system: str, user: str) -> Completion:
        from pydantic_ai import Agent

        parameters = inspect.signature(Agent).parameters
        kwargs: dict[str, Any] = {}
        if "instructions" in parameters:
            kwargs["instructions"] = system
        else:
            kwargs["system_prompt"] = system
        agent = Agent(self.model, **kwargs)
        run_kwargs: dict[str, Any] = {}
        if self.model_settings is not None:
            run_kwargs["model_settings"] = self.model_settings
        result = await agent.run(user, **run_kwargs)
        usage = result.usage
        # Older pydantic-ai exposed usage as a method. The current object is a
        # property that is still callable for compatibility, and calling it warns.
        if not hasattr(usage, "input_tokens") and callable(usage):
            usage = usage()
        output = result.output
        text = output if isinstance(output, str) else str(output)
        cost = getattr(usage, "cost", None)
        return Completion(
            text=text,
            model_name=str(getattr(self.model, "model_name", "unknown")),
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            provider_cost_usd=None if cost is None else str(cost),
            prompt_chars=len(system) + len(user),
            output_chars=len(text),
        )


async def interpret[T: BaseModel](
    completer: TextCompleter,
    *,
    agent_id: str,
    system: str,
    user: str,
    output_type: type[T],
    retries: int = 2,
) -> tuple[T, UsageEvent]:
    """Ask for a JSON object and parse it into ``output_type``.

    Each failed attempt is sent back to the model with the validation error.
    Token usage covers every attempt.
    """

    schema = json.dumps(output_type.model_json_schema())
    prompt = (
        f"AGENT_ID: {agent_id}\n{user}\n\n"
        "Respond with one JSON object and no markdown. The object must match this schema:\n"
        f"{schema}"
    )
    completions: list[Completion] = []
    error = "no attempt"
    for _ in range(retries + 1):
        completion = await completer.complete(system=system, user=prompt)
        completions.append(completion)
        try:
            value = output_type.model_validate_json(_extract_json(completion.text))
        except (ValidationError, ValueError) as exc:
            error = str(exc)
            prompt = (
                f"AGENT_ID: {agent_id}\n{user}\n\n"
                "Your previous response failed validation:\n"
                f"{error}\n"
                "Respond with one JSON object and no markdown. Schema:\n"
                f"{schema}"
            )
            continue
        return value, price_usage(agent_id, completions)
    raise OutputError(error)


def resolve_provider(name: str) -> str:
    """``auto`` uses Poe when ``POE_API_KEY`` is set, and the fake provider otherwise."""

    if name == "auto":
        return "poe" if os.getenv("POE_API_KEY", "").strip() else "fake"
    return name


def build_completer(
    provider: str,
    scripts: ScriptLibrary | None = None,
    model: str | None = None,
    web_search: bool | None = None,
    reasoning_effort: str | None = None,
) -> TextCompleter:
    """Build the completer for a provider name."""

    kind = resolve_provider(provider)
    if kind == "fake":
        if scripts is None:
            raise ProviderError("the fake provider needs a script library")
        from pydantic_ai.models.function import FunctionModel

        return PydanticAICompleter(FunctionModel(scripts, model_name="fake"))
    settings = (
        poe_request_settings(web_search=web_search, reasoning_effort=reasoning_effort)
        if kind == "poe"
        else None
    )
    return PydanticAICompleter(build_model(kind, model=model), model_settings=settings)


DEFAULT_POE_MODELS = (
    "Claude-Haiku-5.5",
    "Claude-Sonnet-5.5",
    "Gemini-4-Hydrogen",
    "Gemini-3.8-Flash",
    "GPT-5.4",
    "Claude-Sonnet-4.5",
)
DEFAULT_POE_MODEL = "Claude-Haiku-5.5"


def poe_request_settings(
    *,
    web_search: bool | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Body fields sent with every Poe chat completion.

    ``POE_WEB_SEARCH`` wins over the settings file. When neither is set, web
    search stays off. Poe turns web search on for several Claude and Gemini
    bots, and a page fetched that way would be untrusted text plus extra
    points. ``POE_REASONING_EFFORT``, including an empty value, wins over the
    file. The default is ``low``. An empty value omits the field. These keys
    were not checked against a live bot. A bot that rejects ``reasoning_effort``
    can set the variable empty.
    """

    extra: dict[str, Any] = {"web_search": _web_search(web_search)}
    effort = _reasoning(reasoning_effort)
    if effort:
        extra["reasoning_effort"] = effort
    return {"extra_body": extra}


def poe_model_choices(*, stored_models: str = "", stored_model: str = "") -> list[str]:
    """Bot names for the dashboard. ``POE_MODELS`` replaces the file and the default.

    ``POE_MODEL`` is added when it is not already in that list. A non-empty
    settings-file model is used only when the environment variable is empty.
    """

    raw = os.getenv("POE_MODELS", "").strip() or stored_models.strip()
    if raw:
        names = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        names = list(DEFAULT_POE_MODELS)
    extra = os.getenv("POE_MODEL", "").strip() or stored_model.strip()
    if extra and extra not in names:
        names.append(extra)
    if extra and extra in names:
        names = [extra, *[name for name in names if name != extra]]
    return names


def _web_search(file_value: bool | None) -> bool:
    raw = os.getenv("POE_WEB_SEARCH", "").strip().lower()
    if raw:
        return raw in {"1", "true", "yes", "on"}
    if file_value is not None:
        return file_value
    return False


def _reasoning(file_value: str | None) -> str:
    if "POE_REASONING_EFFORT" in os.environ:
        return os.environ["POE_REASONING_EFFORT"].strip()
    if file_value is not None:
        return file_value.strip()
    return "low"


def build_model(provider: str, model: str | None = None) -> Any:
    """Return a PydanticAI model for a live provider.

    ``fake`` is handled by ``build_completer``. The live providers all return
    a PydanticAI model object so the agent code stays the same.
    """

    if provider == "poe":
        return _poe_model(model)
    if provider == "openai":
        return _openai_model()
    if provider == "anthropic":
        return _anthropic_model()
    if provider == "ollama":
        return _ollama_model()
    raise ProviderError(
        f"unknown provider {provider!r}. Choose auto, fake, poe, openai, anthropic, or ollama."
    )


def _poe_model(model: str | None = None) -> Any:
    key = os.getenv("POE_API_KEY", "").strip()
    if not key:
        raise ProviderError("POE_API_KEY is not set. Export it, or run with --provider fake.")
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    # Chat Completions, not the OpenAI Responses API. Poe implements
    # /v1/chat/completions. A per-run name wins over POE_MODEL.
    chosen = (model or "").strip() or os.getenv("POE_MODEL", DEFAULT_POE_MODEL)
    return OpenAIChatModel(
        chosen,
        provider=OpenAIProvider(
            base_url=os.getenv("POE_BASE_URL", "https://api.poe.com/v1"),
            api_key=key,
        ),
    )


def _openai_model() -> Any:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise ProviderError("OPENAI_API_KEY is not set.")
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIChatModel(
        os.getenv("OPENAI_MODEL", "gpt-4o"),
        provider=OpenAIProvider(api_key=key),
    )


def _anthropic_model() -> Any:
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise ProviderError("ANTHROPIC_API_KEY is not set.")
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    return AnthropicModel(
        os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"),
        provider=AnthropicProvider(api_key=key),
    )


def _ollama_model() -> Any:
    """Ollama exposes an OpenAI-compatible server on localhost by default."""

    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIChatModel(
        os.getenv("OLLAMA_MODEL", "llama3.1"),
        provider=OpenAIProvider(
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
            api_key="ollama",
        ),
    )


def _extract_json(text: str) -> str:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("response did not contain a JSON object")
    return text[start : end + 1]


def _flatten(messages: list[Any]) -> str:
    chunks: list[str] = []
    for message in messages:
        for part in getattr(message, "parts", []):
            content = getattr(part, "content", "")
            if isinstance(content, str):
                chunks.append(content)
    return "\n".join(chunks)
