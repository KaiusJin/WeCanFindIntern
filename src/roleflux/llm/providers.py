"""Canonical provider names and capabilities shared by all AI sections."""

from __future__ import annotations

from typing import Literal

ProviderName = Literal[
    "Gemini", "OpenAI", "DeepSeek", "GLM", "Qwen", "Ollama", "CodexCLI", "ClaudeCodeCLI"
]
SUPPORTED_LLM_PROVIDERS = frozenset(
    {"Gemini", "OpenAI", "DeepSeek", "GLM", "Qwen", "Ollama", "CodexCLI", "ClaudeCodeCLI"}
)
JSON_RESPONSE_PROVIDERS = frozenset({"OpenAI", "DeepSeek", "GLM", "Qwen", "Ollama"})
# Local command-line agents that run on the user's own subscription login.
CLI_PROVIDERS = frozenset({"CodexCLI", "ClaudeCodeCLI"})
# Providers that need no API key from the request.
KEYLESS_PROVIDERS = frozenset({"Ollama"}) | CLI_PROVIDERS


def requires_api_key(provider: str) -> bool:
    return provider not in KEYLESS_PROVIDERS


def requires_model_name(provider: str) -> bool:
    """CLI providers fall back to the model configured in the CLI itself."""

    return provider not in CLI_PROVIDERS
