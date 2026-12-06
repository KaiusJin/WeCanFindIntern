"""LLM gateway endpoints: local CLI provider status for Settings."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter

from wecanfindintern.llm.cli_providers import cli_status
from wecanfindintern.llm.providers import CLI_PROVIDERS

llm_router = APIRouter(prefix="/api/v1/llm", tags=["LLM"])


@llm_router.get("/cli-status")
async def llm_cli_status() -> dict[str, Any]:
    """Whether Codex CLI and Claude Code CLI are installed and signed in."""

    providers = sorted(CLI_PROVIDERS)
    statuses = await asyncio.gather(
        *(asyncio.to_thread(cli_status, provider) for provider in providers)
    )
    return {status.provider: status.as_dict() for status in statuses}
