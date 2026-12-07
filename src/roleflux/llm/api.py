"""LLM gateway endpoints: CLI status and sign-in, and warm-up of local models."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from roleflux.llm.cli_providers import cli_status
from roleflux.llm.providers import CLI_PROVIDERS
from roleflux.llm.warmup import open_cli_login, warm_ollama

llm_router = APIRouter(prefix="/api/v1/llm", tags=["LLM"])


@llm_router.get("/cli-status")
async def llm_cli_status() -> dict[str, Any]:
    """Whether Codex CLI and Claude Code CLI are installed and signed in."""

    providers = sorted(CLI_PROVIDERS)
    statuses = await asyncio.gather(
        *(asyncio.to_thread(cli_status, provider) for provider in providers)
    )
    return {status.provider: status.as_dict() for status in statuses}


class CliLoginRequest(BaseModel):
    provider: str


@llm_router.post("/cli-login", status_code=202)
async def llm_cli_login(payload: CliLoginRequest) -> dict[str, Any]:
    """Open a terminal running the CLI's sign-in command; poll /cli-status afterwards."""

    if payload.provider not in CLI_PROVIDERS:
        raise HTTPException(status_code=422, detail="Unknown CLI provider.")
    try:
        await asyncio.to_thread(open_cli_login, payload.provider)
    except (FileNotFoundError, OSError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"opened": True}


class WarmupRequest(BaseModel):
    provider: str | None = None
    model_name: str | None = None
    api_base: str | None = None


_warmups: set[asyncio.Task[Any]] = set()


@llm_router.post("/warmup", status_code=202)
async def llm_warmup(payload: WarmupRequest) -> dict[str, Any]:
    """Load the selected chat model ahead of time. Only Ollama needs this."""

    if payload.provider != "Ollama" or not payload.model_name:
        return {"warming": False}
    task = asyncio.create_task(
        asyncio.to_thread(warm_ollama, payload.model_name, api_base=payload.api_base)
    )
    _warmups.add(task)
    task.add_done_callback(_warmups.discard)
    return {"warming": True}
