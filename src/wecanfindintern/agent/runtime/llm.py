"""Structured LLM calls for runtime nodes: JSON → Pydantic, with one repair attempt."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.llm.config import LlmConfig
from wecanfindintern.llm.gateway import LLMError, complete_json, json_response_format

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def tier_config(deps: AgentDeps, tier: str) -> LlmConfig:
    if deps.llm is None:
        raise ToolError("llm_config_missing", "AI model configuration is required.")
    return deps.llm.pick(tier)


def _call(config: LlmConfig, system: str, user: str, timeout: float, use_cache: bool):
    return complete_json(
        provider=config.provider,
        model_name=config.model_name,
        api_key=config.api_key,
        api_base=config.api_base,
        system_prompt=system,
        user_prompt=user,
        response_format=json_response_format(config.provider),
        timeout_seconds=max(timeout, config.timeout_seconds),
        use_cache=use_cache,
    )


def _schema_hint(schema: type[BaseModel]) -> str:
    return json.dumps(schema.model_json_schema(), ensure_ascii=False)


async def structured(
    deps: AgentDeps,
    schema: type[T],
    *,
    system: str,
    user: str,
    tier: str = "fast",
    timeout: float = 90.0,
    use_cache: bool = False,
    include_schema: bool = True,
) -> T:
    """Return a validated ``schema`` instance or raise ``ToolError``.

    The schema is appended to the system prompt so every provider (including
    ones without JSON mode) sees the exact shape. One repair round gets the
    validation error and the invalid output.
    """

    config = tier_config(deps, tier)
    system_prompt = system
    if include_schema:
        system_prompt += (
            "\n\nReturn exactly one JSON object matching this JSON Schema:\n" + _schema_hint(schema)
        )
    try:
        result = await asyncio.to_thread(_call, config, system_prompt, user, timeout, use_cache)
    except LLMError as error:
        raise ToolError("llm_failed", str(error)) from error
    try:
        return schema.model_validate(_unwrap(result.data, schema))
    except ValidationError as first_error:
        logger.info("Structured output invalid; repairing once: schema=%s", schema.__name__)
        repair_user = (
            "Your previous output did not match the schema.\n"
            f"Validation errors:\n{str(first_error)[:3000]}\n\n"
            "Previous output:\n"
            + json.dumps(result.data, ensure_ascii=False, default=str)[:8000]
            + "\n\nReturn the corrected JSON object only."
        )
        try:
            repaired = await asyncio.to_thread(
                _call, config, system_prompt, repair_user, timeout, False
            )
        except LLMError as error:
            raise ToolError("llm_failed", str(error)) from error
        try:
            return schema.model_validate(_unwrap(repaired.data, schema))
        except ValidationError as second_error:
            raise ToolError(
                "llm_invalid_output", f"{schema.__name__}: {str(second_error)[:500]}"
            ) from second_error


def _unwrap(data: object, schema: type[BaseModel]) -> object:
    """Accept ``{"<SchemaName>": {...}}`` and single-key wrappers some models add."""

    if isinstance(data, dict) and len(data) == 1:
        ((key, value),) = data.items()
        if isinstance(value, dict) and key not in schema.model_fields:
            return value
    return data
