"""Offline tests for LLM provider routing and tool-call parsing."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from triage_scribe.config import Settings
from triage_scribe.llm import (
    DEFAULT_LLM_MODELS,
    TRIAGE_TOOL_NAME,
    AnthropicLLM,
    OpenAICompatibleLLM,
    get_llm,
)


def _settings(**overrides) -> Settings:
    """Build Settings ignoring any local ``.env``.

    Provider-routing assertions below check default-model selection and the
    missing-key error path; both must be deterministic regardless of the
    developer's environment, so the dotenv file must not leak in (CLAUDE.md
    determinism rule). The live tests, by contrast, deliberately read ``.env``.
    """
    return Settings(_env_file=None, **overrides)


def _core_payload() -> dict:
    return {
        "summary": "External SSH brute force with one successful login.",
        "classification": "TP",
        "classification_rationale": "A successful login during the burst requires escalation.",
        "recommended_action": "Follow brute_force_playbook.md and review the account.",
        "confidence": "High",
    }


class _FakeCompletions:
    def __init__(self, response) -> None:
        self.response = response
        self.request: dict | None = None

    def create(self, **kwargs):
        self.request = kwargs
        return self.response


def _fake_openai_response(arguments: object, name: str = TRIAGE_TOOL_NAME):
    tool_call = SimpleNamespace(
        function=SimpleNamespace(name=name, arguments=arguments)
    )
    message = SimpleNamespace(tool_calls=[tool_call])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _openai_compatible_with_fake_client(completions: _FakeCompletions):
    llm = OpenAICompatibleLLM.__new__(OpenAICompatibleLLM)
    llm._client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    llm._model = "test-model"
    llm._max_tokens = 123
    llm._strict_tool = True
    llm._forced_tool_choice = True
    llm._max_tokens_param = "max_completion_tokens"
    llm._temperature = 0.0
    return llm


def test_get_llm_accepts_anthropic_and_claude_alias() -> None:
    for provider in ("anthropic", "claude"):
        llm = get_llm(
            _settings(llm_provider=provider, anthropic_api_key="test")
        )
        assert isinstance(llm, AnthropicLLM)
        assert llm._model == DEFAULT_LLM_MODELS["anthropic"]


def test_get_llm_openai_provider() -> None:
    llm = get_llm(_settings(llm_provider="openai", openai_api_key="test"))
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm._model == DEFAULT_LLM_MODELS["openai"]
    assert llm._strict_tool is True
    assert llm._forced_tool_choice is True
    assert llm._max_tokens_param == "max_completion_tokens"


def test_get_llm_deepseek_provider() -> None:
    settings = _settings(llm_provider="deepseek", deepseek_api_key="test")
    llm = get_llm(settings)
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm._model == DEFAULT_LLM_MODELS["deepseek"]
    assert llm._strict_tool is False
    # DeepSeek "thinking" models reject a forced tool_choice, so we use "auto".
    assert llm._forced_tool_choice is False
    assert llm._max_tokens_param == "max_tokens"
    assert str(llm._client.base_url).rstrip("/") == settings.deepseek_base_url


def test_get_llm_threads_default_temperature_zero() -> None:
    for settings in (
        _settings(llm_provider="anthropic", anthropic_api_key="test"),
        _settings(llm_provider="openai", openai_api_key="test"),
        _settings(llm_provider="deepseek", deepseek_api_key="test"),
    ):
        assert get_llm(settings)._temperature == 0.0


def test_get_llm_threads_explicit_temperature() -> None:
    llm = get_llm(
        _settings(
            llm_provider="deepseek",
            deepseek_api_key="test",
            llm_temperature=0.7,
        )
    )
    assert llm._temperature == 0.7


def test_settings_default_temperature_is_zero() -> None:
    assert Settings(_env_file=None).llm_temperature == 0.0


def test_get_llm_uses_explicit_model_override() -> None:
    llm = get_llm(
        _settings(
            llm_provider="openai",
            llm_model="gpt-custom",
            openai_api_key="test",
        )
    )
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm._model == "gpt-custom"


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (_settings(llm_provider="anthropic"), "ANTHROPIC_API_KEY"),
        (_settings(llm_provider="openai"), "OPENAI_API_KEY"),
        (_settings(llm_provider="deepseek"), "DEEPSEEK_API_KEY"),
    ],
)
def test_get_llm_missing_provider_key_fails(settings: Settings, message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        get_llm(settings)


def test_get_llm_unknown_provider_fails() -> None:
    with pytest.raises(ValueError, match="unsupported LLM_PROVIDER"):
        get_llm(_settings(llm_provider="bogus"))


def test_openai_compatible_llm_forces_triage_tool_and_decodes_arguments() -> None:
    payload = _core_payload()
    completions = _FakeCompletions(_fake_openai_response(json.dumps(payload)))
    llm = _openai_compatible_with_fake_client(completions)

    result = llm.summarize("system prompt", "user prompt")

    assert result == payload
    assert completions.request is not None
    assert completions.request["messages"] == [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "user prompt"},
    ]
    assert completions.request["tool_choice"] == {
        "type": "function",
        "function": {"name": TRIAGE_TOOL_NAME},
    }
    function = completions.request["tools"][0]["function"]
    assert function["name"] == TRIAGE_TOOL_NAME
    assert function["strict"] is True
    assert completions.request["max_completion_tokens"] == 123
    # Determinism is pinned: the request must carry an explicit temperature.
    assert completions.request["temperature"] == 0


def test_openai_compatible_llm_auto_choice_falls_back_to_content() -> None:
    """tool_choice='auto' (DeepSeek thinking): the model may answer in the
    message content with no tool_call; that JSON body is accepted too."""
    payload = _core_payload()
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(tool_calls=None, content=json.dumps(payload))
            )
        ]
    )
    completions = _FakeCompletions(response)
    llm = _openai_compatible_with_fake_client(completions)
    llm._forced_tool_choice = False

    result = llm.summarize("system", "user")

    assert result == payload
    assert completions.request["tool_choice"] == "auto"


def test_openai_compatible_llm_rejects_missing_tool_call() -> None:
    completions = _FakeCompletions(_fake_openai_response("{}", name="other"))
    llm = _openai_compatible_with_fake_client(completions)

    with pytest.raises(RuntimeError, match="submit_triage"):
        llm.summarize("system", "user")


def test_openai_compatible_llm_rejects_invalid_json_arguments() -> None:
    completions = _FakeCompletions(_fake_openai_response("{not json"))
    llm = _openai_compatible_with_fake_client(completions)

    with pytest.raises(RuntimeError, match="invalid JSON"):
        llm.summarize("system", "user")
