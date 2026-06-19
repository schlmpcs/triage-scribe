"""LLM seam: provider clients + structured-output enforcement.

The pipeline depends only on the :class:`LLMClient` protocol, so a mock
replaces the real provider in tests. Provider backends enforce the §5 schema by
forcing a single ``submit_triage`` tool; the returned tool/function arguments
are the structured object. (Schema-invalid output is caught and retried once by
the service, then fails loudly — SPEC §7.5.)
"""

from __future__ import annotations

import json
from typing import Literal, Protocol

from .config import Settings
from .models import LLM_OUTPUT_SCHEMA

TRIAGE_TOOL_NAME = "submit_triage"
Provider = Literal["anthropic", "openai", "deepseek"]

DEFAULT_LLM_MODELS: dict[Provider, str] = {
    "anthropic": "claude-opus-4-8",
    "openai": "gpt-5.4-mini",
    "deepseek": "deepseek-v4-flash",
}


class LLMClient(Protocol):
    """Single-call structured summarizer. Returns the raw structured dict."""

    def summarize(self, system: str, user: str) -> dict: ...


class AnthropicLLM:
    """Anthropic Claude backend. Structured output via forced tool-use."""

    def __init__(
        self,
        model: str,
        api_key: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> None:
        import anthropic  # lazy import: only when the real backend is used

        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature

    def summarize(self, system: str, user: str) -> dict:
        tool = {
            "name": TRIAGE_TOOL_NAME,
            "description": "Return the structured first-pass triage of the offense.",
            "input_schema": LLM_OUTPUT_SCHEMA,
            "strict": True,
        }
        response = self._client.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            temperature=self._temperature,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": TRIAGE_TOOL_NAME},
            messages=[{"role": "user", "content": user}],
        )
        for block in response.content:
            if getattr(block, "type", None) == "tool_use" and block.name == TRIAGE_TOOL_NAME:
                return dict(block.input)
        raise RuntimeError(
            "LLM response did not contain the expected 'submit_triage' tool_use block"
        )


class OpenAICompatibleLLM:
    """OpenAI Chat Completions-compatible backend.

    Used for OpenAI directly and for DeepSeek through its OpenAI-compatible API.
    """

    def __init__(
        self,
        model: str,
        api_key: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        *,
        base_url: str | None = None,
        strict_tool: bool = True,
        forced_tool_choice: bool = True,
        max_tokens_param: Literal["max_completion_tokens", "max_tokens"] = (
            "max_completion_tokens"
        ),
    ) -> None:
        from openai import OpenAI  # lazy import: only when this backend is used

        client_args = {"api_key": api_key}
        if base_url:
            client_args["base_url"] = base_url
        self._client = OpenAI(**client_args)
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._strict_tool = strict_tool
        # Force the model to call submit_triage when the provider allows it.
        # DeepSeek "thinking" models reject a forced tool_choice, so they use
        # "auto" and we fall back to parsing the message content if needed.
        self._forced_tool_choice = forced_tool_choice
        self._max_tokens_param = max_tokens_param

    def summarize(self, system: str, user: str) -> dict:
        function = {
            "name": TRIAGE_TOOL_NAME,
            "description": "Return the structured first-pass triage of the offense.",
            "parameters": LLM_OUTPUT_SCHEMA,
        }
        if self._strict_tool:
            function["strict"] = True

        tool_choice = (
            {"type": "function", "function": {"name": TRIAGE_TOOL_NAME}}
            if self._forced_tool_choice
            else "auto"
        )
        request = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "tools": [{"type": "function", "function": function}],
            "tool_choice": tool_choice,
            "temperature": self._temperature,
            self._max_tokens_param: self._max_tokens,
        }
        response = self._client.chat.completions.create(**request)
        choices = getattr(response, "choices", None) or []
        if not choices:
            raise RuntimeError("LLM response did not contain any choices")

        message = choices[0].message
        for call in getattr(message, "tool_calls", None) or []:
            function_call = getattr(call, "function", None)
            if getattr(function_call, "name", None) != TRIAGE_TOOL_NAME:
                continue
            arguments = getattr(function_call, "arguments", None)
            return _decode_tool_arguments(arguments)

        # Under tool_choice="auto" the model may answer in the message content
        # instead of emitting a tool call; accept a JSON object body too.
        content = getattr(message, "content", None)
        if content:
            return _decode_tool_arguments(content)

        raise RuntimeError(
            "LLM response did not contain the expected 'submit_triage' tool call"
        )


def _decode_tool_arguments(arguments: object) -> dict:
    """Return OpenAI-compatible function-call arguments as a dict."""
    if isinstance(arguments, dict):
        return dict(arguments)
    if not isinstance(arguments, str):
        raise RuntimeError("LLM tool call arguments were not JSON")
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"LLM tool call arguments were invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("LLM tool call arguments must decode to a JSON object")
    return parsed


def _normalize_provider(provider: str) -> Provider:
    normalized = provider.strip().lower()
    if normalized == "claude":
        return "anthropic"
    if normalized in ("anthropic", "openai", "deepseek"):
        return normalized  # type: ignore[return-value]
    raise ValueError(
        "unsupported LLM_PROVIDER "
        f"{provider!r} (expected 'anthropic'/'claude', 'openai', or 'deepseek')"
    )


def _model_for(settings: Settings, provider: Provider) -> str:
    return (settings.llm_model or "").strip() or DEFAULT_LLM_MODELS[provider]


def get_llm(settings: Settings) -> LLMClient:
    """Construct the configured LLM client. Fails loudly without a key."""
    provider = _normalize_provider(settings.llm_provider)
    model = _model_for(settings, provider)

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=anthropic requires ANTHROPIC_API_KEY. Set it in "
                "the environment or .env (see .env.example)."
            )
        return AnthropicLLM(
            model,
            settings.anthropic_api_key,
            settings.llm_max_tokens,
            settings.llm_temperature,
        )

    if provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=openai requires OPENAI_API_KEY. Set it in the "
                "environment or .env (see .env.example)."
            )
        return OpenAICompatibleLLM(
            model,
            settings.openai_api_key,
            settings.llm_max_tokens,
            settings.llm_temperature,
            strict_tool=True,
            forced_tool_choice=True,
            max_tokens_param="max_completion_tokens",
        )

    if not settings.deepseek_api_key:
        raise RuntimeError(
            "LLM_PROVIDER=deepseek requires DEEPSEEK_API_KEY. Set it in the "
            "environment or .env (see .env.example)."
        )
    return OpenAICompatibleLLM(
        model,
        settings.deepseek_api_key,
        settings.llm_max_tokens,
        settings.llm_temperature,
        base_url=settings.deepseek_base_url,
        strict_tool=False,
        # DeepSeek "thinking" models reject a forced tool_choice; use "auto".
        forced_tool_choice=False,
        max_tokens_param="max_tokens",
    )
