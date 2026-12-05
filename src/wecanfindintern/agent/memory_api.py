"""Memory, preference, and embedding configuration endpoints for the AI Agent section."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from wecanfindintern.agent.dependencies import (
    activate_embedding_config,
    get_memory_manager,
)
from wecanfindintern.agent.memory.preferences import PREFERENCE_KEYS
from wecanfindintern.agent.models import AgentEmbeddingConfigRequest
from wecanfindintern.recommendations.embeddings import EmbeddingConfig

memory_router = APIRouter()


@memory_router.put("/embedding-config")
async def configure_agent_embedding(
    payload: AgentEmbeddingConfigRequest,
    request: Request,
) -> dict[str, Any]:
    """Keep corpus indexing aligned with the embedding profile saved in the UI."""

    try:
        config = EmbeddingConfig.from_values(
            provider=payload.provider,
            model=payload.model,
            dimensions=payload.dimensions,
            api_key=payload.api_key,
            api_base=payload.api_base,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    changed = activate_embedding_config(request, config)
    return {
        "configured": True,
        "changed": changed,
        "provider": config.provider,
        "model": config.model,
        "dimensions": config.dimensions,
    }


@memory_router.get("/sessions/{session_id}/memory")
async def agent_memory_status(
    session_id: UUID,
    request: Request,
) -> dict[str, Any]:
    memory = get_memory_manager(request)
    store = memory.store()
    state = await store.load_session_state(session_id)
    preferences = await store.load_user_preferences()
    memories = await store.load_active_memories(200)
    summary_backlog = await store.unsummarized_token_count(
        session_id, state.summary_covers_through_message_id
    )
    extraction_backlog = await store.unsummarized_token_count(
        session_id, state.extraction_covers_through_message_id
    )
    return {
        "session_id": str(session_id),
        "summary": {
            "version": state.summary_version,
            "token_count": state.summary_token_count,
            "has_summary": bool(state.summary_text),
            "unsummarized_tokens": summary_backlog,
        },
        "long_term_memory": {
            "active_count": len(memories),
            "enabled": preferences.get("LONG_TERM_MEMORY", "ENABLED") != "DISABLED",
        },
        "extraction_backlog_tokens": extraction_backlog,
        "memories": [
            {
                "id": str(item.id),
                "memory_type": item.memory_type,
                "content": item.content,
                "confidence": item.confidence,
            }
            for item in memories
        ],
    }


@memory_router.get("/preferences")
async def list_agent_preferences(request: Request) -> dict[str, str]:
    return await get_memory_manager(request).get_preferences()


@memory_router.put("/preferences/{key}")
async def set_agent_preference(
    key: str,
    payload: dict[str, str],
    request: Request,
) -> dict[str, str]:
    try:
        value = await get_memory_manager(request).set_preference(
            key, payload.get("value", "")
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {key: value}


@memory_router.delete("/preferences/{key}")
async def delete_agent_preference(
    key: str,
    request: Request,
) -> dict[str, bool]:
    if key not in PREFERENCE_KEYS:
        raise HTTPException(status_code=422, detail=f"Unknown preference key: {key}")
    deleted = await get_memory_manager(request).clear_preference(key)
    return {"deleted": deleted}


@memory_router.delete("/memories/{memory_id}")
async def delete_agent_memory(
    memory_id: UUID,
    request: Request,
) -> dict[str, bool]:
    deleted = await get_memory_manager(request).store().delete_memory(memory_id)
    return {"deleted": deleted}
