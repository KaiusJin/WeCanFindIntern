"""Unified LLM gateway: provider routing, bounded latency, retries, and usage.

All AI features should go through :func:`complete_json` so that provider
handling, API key sanitization, JSON parsing, timeouts, retries and token usage
are implemented exactly once. Business modules keep only their prompts and the
interpretation of the parsed result.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from wecanfindintern.llm import cache as llm_cache
from wecanfindintern.llm.json_utils import (
    clean_json_text,
    extract_json_array_objects,
    json_response_format,
    parse_json,
)
from wecanfindintern.llm.providers import (
    CLI_PROVIDERS,
    JSON_RESPONSE_PROVIDERS,
    SUPPORTED_LLM_PROVIDERS,
    requires_api_key,
    requires_model_name,
)
from wecanfindintern.llm.streaming import async_stream_text

__all__ = [
    "LLMError",
    "LLMResult",
    "async_stream_text",
    "clean_api_key",
    "clean_json_text",
    "complete_json",
    "extract_json_array_objects",
    "json_response_format",
    "parse_json",
    "resolve_api_key",
    "stream_text",
]


class LLMError(RuntimeError):
    """Raised when a provider call or its JSON response cannot be completed."""

    def __init__(self, provider: str, message: str, *, model: str | None = None) -> None:
        self.provider = provider
        self.model = model
        super().__init__(f"{provider} error: {message}")


@dataclass(frozen=True, slots=True)
class LLMResult:
    data: Any
    usage: dict[str, Any]
    provider: str
    model: str


def clean_api_key(api_key: str) -> str:
    """Strip whitespace/quotes and a leading ``Bearer`` prefix from a key."""

    cleaned = re.sub(r"[\r\n\t\s'\"]+", "", api_key.strip())
    if cleaned.startswith("Bearer"):
        cleaned = cleaned[6:].strip()
    return cleaned


def resolve_api_key(provider: str, api_key: str | None = None) -> str:
    """Validate and sanitize an API key supplied by the caller."""

    if not requires_api_key(provider):
        return "local"
    if api_key and api_key.strip():
        cleaned = clean_api_key(api_key)
        if cleaned:
            return cleaned
    raise LLMError(provider, f"Missing {provider} API key. Please enter your API key in Settings.")


def complete_json(
    *,
    provider: str,
    model_name: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    response_format: dict[str, str] | None = None,
    api_base: str | None = None,
    timeout_seconds: float = 60.0,
    max_retries: int = 1,
    use_cache: bool = False,
) -> LLMResult:
    """Return parsed JSON from the selected provider with bounded latency.

    Transient transport failures are retried with exponential backoff up to
    ``max_retries`` extra attempts. Validation and JSON parsing failures raise
    :class:`LLMError` without retrying, so malformed model output is surfaced
    to the caller instead of silently multiplying cost.
    """

    model = _validated_model(provider, model_name)
    key = _validated_key(provider, api_key)
    cache_entry: str | None = None
    cache_store_key: str | None = None
    if use_cache and llm_cache.cache_enabled():
        cache_store_key = llm_cache.cache_key(provider, model_name, system_prompt, user_prompt)
        cache_entry = llm_cache.lookup(cache_store_key)
        if cache_entry is not None:
            return LLMResult(
                data=parse_json(cache_entry),
                usage={"cached": True},
                provider=provider,
                model=model_name,
            )
    delay = 1.0
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            if provider in CLI_PROVIDERS:
                from wecanfindintern.llm.cli_providers import cli_complete_json

                result = cli_complete_json(
                    provider=provider,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    timeout_seconds=timeout_seconds,
                )
            elif provider in JSON_RESPONSE_PROVIDERS:
                result = _openai_compatible(
                    provider=provider,
                    api_key=key,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_format=response_format,
                    api_base=api_base,
                    timeout_seconds=timeout_seconds,
                )
            else:
                result = _gemini(
                    api_key=key,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    timeout_seconds=timeout_seconds,
                )
            if cache_store_key is not None:
                llm_cache.store(
                    cache_store_key,
                    provider,
                    model_name,
                    json.dumps(result.data, ensure_ascii=False, default=str),
                )
            return result
        except LLMError:
            raise
        except Exception as error:
            if not _is_transient(error):
                raise LLMError(provider, _error_message(error), model=model) from error
            last_error = error
            if attempt >= max_retries:
                break
            time.sleep(delay)
            delay *= 2
    raise LLMError(provider, _error_message(last_error), model=model) from last_error


def _validated_model(provider: str, model_name: str | None) -> str:
    if provider not in SUPPORTED_LLM_PROVIDERS:
        raise LLMError(provider, f"Unsupported provider: {provider}", model=model_name)
    model = (model_name or "").strip().replace("models/", "")
    if not model and requires_model_name(provider):
        raise LLMError(provider, "No AI model selected. Please select a model in Settings.")
    return model


def _validated_key(provider: str, api_key: str | None) -> str:
    if not requires_api_key(provider):
        return "local"
    key = clean_api_key(api_key or "")
    if not key:
        raise LLMError(
            provider,
            f"Missing {provider} API key. Please enter your API key in Settings.",
        )
    return key


_TRANSIENT_STATUS_CODES = frozenset({408, 409, 429, 500, 502, 503, 504})


def _is_transient(error: Exception) -> bool:
    """Only network, timeout, rate-limit and server errors are worth retrying.

    Authentication, permission, bad-request and not-found errors fail the same
    way on every attempt, so retrying them only delays the error message.
    """

    try:
        import openai

        if isinstance(error, openai.APIConnectionError):  # includes APITimeoutError
            return True
        if isinstance(error, openai.APIStatusError):
            return error.status_code in _TRANSIENT_STATUS_CODES
    except ImportError:  # pragma: no cover - openai is a hard dependency
        pass
    code = getattr(error, "code", None)  # google.api_core errors carry the HTTP status
    if isinstance(code, int):
        return code in _TRANSIENT_STATUS_CODES
    return isinstance(error, (ConnectionError, TimeoutError))


def _error_message(error: Exception | None) -> str:
    return str(error) if error is not None else "unknown error"


def _ollama_openai_base(value: str) -> str:
    """Ollama serves its OpenAI-compatible API under ``/v1``; accept either form."""

    base = value.strip().rstrip("/")
    return base if base.endswith("/v1") else f"{base}/v1"


def _openai_base_url(provider: str, api_base: str | None) -> str | None:
    if provider == "Ollama":
        return _ollama_openai_base(
            api_base or os.environ.get("OLLAMA_API_BASE") or "http://localhost:11434"
        )
    if api_base:
        return api_base
    if provider == "DeepSeek":
        return os.environ.get("DEEPSEEK_API_BASE", "https://api.deepseek.com")
    if provider == "GLM":
        return os.environ.get("GLM_API_BASE", "https://open.bigmodel.cn/api/paas/v4")
    if provider == "Qwen":
        return os.environ.get(
            "QWEN_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
    return None


def stream_text(
    *,
    provider: str,
    model_name: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    api_base: str | None = None,
    timeout_seconds: float = 120.0,
) -> Iterator[str]:
    """Yield raw text deltas from the selected provider (no JSON handling).

    Consumed for streaming UI responses; every provider failure is raised as
    :class:`LLMError`, exactly like :func:`complete_json`. No retry: a stream
    that already produced output cannot be safely replayed.
    """

    model = _validated_model(provider, model_name)
    key = _validated_key(provider, api_key)
    try:
        if provider in CLI_PROVIDERS:
            from wecanfindintern.llm.cli_providers import cli_stream_text

            yield from cli_stream_text(
                provider=provider,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_seconds=timeout_seconds,
            )
        elif provider in JSON_RESPONSE_PROVIDERS:
            yield from _openai_stream(
                provider=provider,
                api_key=key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                api_base=api_base,
                timeout_seconds=timeout_seconds,
            )
        else:
            yield from _gemini_stream(
                api_key=key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_seconds=timeout_seconds,
            )
    except LLMError:
        raise
    except Exception as error:
        raise LLMError(provider, _error_message(error), model=model) from error


def _openai_stream(
    *,
    provider: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    api_base: str | None = None,
    timeout_seconds: float,
) -> Iterator[str]:
    from openai import OpenAI

    client = OpenAI(
        api_key=api_key,
        base_url=_openai_base_url(provider, api_base),
        timeout=timeout_seconds,
        max_retries=0,
    )
    stream = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        stream=True,
    )
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


def _gemini_stream(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float,
) -> Iterator[str]:
    import google.generativeai as genai

    genai.configure(api_key=api_key, transport="rest")
    genai_model = genai.GenerativeModel(model)
    stream = genai_model.generate_content(
        f"{system_prompt}\n\n{user_prompt}",
        stream=True,
        request_options={"timeout": timeout_seconds},
    )
    for chunk in stream:
        if chunk.text:
            yield chunk.text


def _openai_compatible(
    *,
    provider: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    response_format: dict[str, str] | None,
    api_base: str | None = None,
    timeout_seconds: float,
) -> LLMResult:
    from openai import OpenAI

    base_url = _openai_base_url(provider, api_base)
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_seconds, max_retries=0)
    kwargs: dict[str, Any] = {}
    if response_format:
        kwargs["response_format"] = response_format
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        **kwargs,
    )
    content = response.choices[0].message.content or "{}"
    usage: dict[str, Any] = {}
    if response.usage is not None:
        usage["total_tokens"] = response.usage.total_tokens
        if getattr(response.usage, "prompt_tokens", None) is not None:
            usage["prompt_tokens"] = response.usage.prompt_tokens
        if getattr(response.usage, "completion_tokens", None) is not None:
            usage["completion_tokens"] = response.usage.completion_tokens
    try:
        data = parse_json(content)
    except ValueError as error:
        raise LLMError(provider, f"invalid JSON response: {error}", model=model) from error
    return LLMResult(
        data=data,
        usage=usage,
        provider=provider,
        model=model,
    )


def _gemini(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float,
) -> LLMResult:
    import google.generativeai as genai

    genai.configure(api_key=api_key, transport="rest")
    genai_model = genai.GenerativeModel(model)
    response = genai_model.generate_content(
        f"{system_prompt}\n\n{user_prompt}",
        request_options={"timeout": timeout_seconds},
    )
    if response is None or not response.text:
        raise LLMError("Gemini", f"Gemini model {model} returned empty response.", model=model)
    try:
        data = parse_json(response.text)
    except ValueError as error:
        raise LLMError("Gemini", f"invalid JSON response: {error}", model=model) from error
    return LLMResult(
        data=data,
        usage={},
        provider="Gemini",
        model=model,
    )
