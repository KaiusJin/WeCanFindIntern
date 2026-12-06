from __future__ import annotations

from types import SimpleNamespace

import httpx
import openai
import pytest

from wecanfindintern.llm import gateway
from wecanfindintern.llm.gateway import LLMError, complete_json, stream_text


def _status_error(status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://example.test/v1/chat/completions")
    response = httpx.Response(status, request=request)
    return openai.APIStatusError("boom", response=response, body=None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://localhost:11434", "http://localhost:11434/v1"),
        ("http://localhost:11434/", "http://localhost:11434/v1"),
        ("http://localhost:11434/v1", "http://localhost:11434/v1"),
        ("http://gpu-box:11434/v1/", "http://gpu-box:11434/v1"),
    ],
)
def test_ollama_base_url_accepts_with_or_without_v1(value: str, expected: str) -> None:
    assert gateway._openai_base_url("Ollama", value) == expected


def test_ollama_base_url_defaults_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLLAMA_API_BASE", raising=False)
    assert gateway._openai_base_url("Ollama", None) == "http://localhost:11434/v1"
    monkeypatch.setenv("OLLAMA_API_BASE", "http://127.0.0.1:11434")
    assert gateway._openai_base_url("Ollama", None) == "http://127.0.0.1:11434/v1"


@pytest.mark.parametrize("provider", ["Ollama", "CodexCLI", "ClaudeCodeCLI"])
def test_keyless_providers_accept_missing_key(provider: str) -> None:
    assert gateway._validated_key(provider, None) == "local"
    assert gateway.resolve_api_key(provider, None) == "local"


def test_keyed_provider_rejects_missing_key() -> None:
    with pytest.raises(LLMError, match="Missing OpenAI API key"):
        gateway._validated_key("OpenAI", None)


def test_cli_providers_allow_blank_model_but_api_providers_do_not() -> None:
    assert gateway._validated_model("ClaudeCodeCLI", "") == ""
    with pytest.raises(LLMError, match="No AI model selected"):
        gateway._validated_model("OpenAI", " ")
    with pytest.raises(LLMError, match="Unsupported provider"):
        gateway._validated_model("Nope", "x")


def test_ollama_with_null_key_reaches_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """The agent sends ``api_key=None`` for Ollama; it must not crash before the call."""

    seen: dict[str, object] = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return gateway.LLMResult(data={"ok": True}, usage={}, provider="Ollama", model="m")

    monkeypatch.setattr(gateway, "_openai_compatible", fake)
    result = complete_json(
        provider="Ollama", model_name="m", api_key=None, system_prompt="s", user_prompt="u"
    )
    assert result.data == {"ok": True}
    assert seen["api_key"] == "local"


def test_auth_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake(**_kwargs):
        nonlocal calls
        calls += 1
        raise _status_error(401)

    monkeypatch.setattr(gateway, "_openai_compatible", fake)
    monkeypatch.setattr(gateway.time, "sleep", lambda _s: None)
    with pytest.raises(LLMError, match="DeepSeek error"):
        complete_json(
            provider="DeepSeek",
            model_name="m",
            api_key="sk-x",
            system_prompt="s",
            user_prompt="u",
            max_retries=3,
        )
    assert calls == 1


def test_rate_limits_are_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake(**_kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise _status_error(429)
        return gateway.LLMResult(data=[], usage={}, provider="OpenAI", model="m")

    monkeypatch.setattr(gateway, "_openai_compatible", fake)
    monkeypatch.setattr(gateway.time, "sleep", lambda _s: None)
    result = complete_json(
        provider="OpenAI",
        model_name="m",
        api_key="sk-x",
        system_prompt="s",
        user_prompt="u",
        max_retries=2,
    )
    assert result.data == []
    assert calls == 3


def test_transient_classification() -> None:
    assert gateway._is_transient(_status_error(503))
    assert not gateway._is_transient(_status_error(400))
    assert gateway._is_transient(ConnectionError())
    assert gateway._is_transient(SimpleNamespace(code=429))  # type: ignore[arg-type]
    assert not gateway._is_transient(ValueError("bad"))


def test_stream_errors_are_wrapped_as_llm_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(**_kwargs):
        yield "partial"
        raise _status_error(401)

    monkeypatch.setattr(gateway, "_openai_stream", fake)
    chunks: list[str] = []
    with pytest.raises(LLMError, match="OpenAI error"):
        for chunk in stream_text(
            provider="OpenAI", model_name="m", api_key="k", system_prompt="s", user_prompt="u"
        ):
            chunks.append(chunk)
    assert chunks == ["partial"]


def test_cli_provider_routes_to_cli_module(monkeypatch: pytest.MonkeyPatch) -> None:
    from wecanfindintern.llm import cli_providers

    seen: dict[str, object] = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return gateway.LLMResult(data={"a": 1}, usage={}, provider="CodexCLI", model="default")

    monkeypatch.setattr(cli_providers, "cli_complete_json", fake)
    result = complete_json(
        provider="CodexCLI", model_name="", api_key=None, system_prompt="s", user_prompt="u"
    )
    assert result.data == {"a": 1}
    assert seen["provider"] == "CodexCLI"
    assert seen["model"] == ""
