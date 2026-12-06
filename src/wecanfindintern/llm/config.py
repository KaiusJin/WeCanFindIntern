"""Shared LLM provider configuration value object and request DTO mixin."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from wecanfindintern.llm.providers import ProviderName


@dataclass(frozen=True, slots=True)
class LlmConfig:
    provider: str
    model_name: str
    api_key: str
    api_base: str | None = None
    timeout_seconds: float = 15.0


@dataclass(frozen=True, slots=True)
class LlmTiers:
    """Two model tiers: ``fast`` routes and extracts, ``deep`` drafts and plans."""

    fast: LlmConfig
    deep: LlmConfig

    @classmethod
    def single(cls, config: LlmConfig) -> LlmTiers:
        return cls(fast=config, deep=config)

    def pick(self, tier: str) -> LlmConfig:
        return self.deep if tier == "deep" else self.fast


class LlmRequestMixin(BaseModel):
    """Shared LLM provider fields for HTTP request DTOs."""

    provider: ProviderName = "Gemini"
    model_name: str | None = None
    api_key: str | None = None
    api_base: str | None = None

    def llm_kwargs(self) -> dict[str, Any]:
        """Return keyword arguments for service functions accepting provider fields."""
        return {
            "provider": self.provider,
            "model_name": self.model_name,
            "api_key": self.api_key,
            "api_base": self.api_base,
        }
