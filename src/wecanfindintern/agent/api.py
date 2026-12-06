"""REST endpoints for AI Agent sessions, messages, streaming, and approvals."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.dependencies import (
    AgentRepoDep,
    execution_deps,
    get_agent_repo,
    public_agent_error,
    resolve_message_deps,
)
from wecanfindintern.agent.memory_api import (
    configure_agent_embedding,
    memory_router,
)
from wecanfindintern.agent.models import (
    AgentApproval,
    AgentApprovalDecisionResult,
    AgentDecisionRequest,
    AgentMessage,
    AgentMessageRequest,
    AgentSessionResponse,
    AgentToolCall,
)
from wecanfindintern.agent.orchestrator import AgentOrchestrator
from wecanfindintern.platform.sse import async_event_sse

__all__ = [
    "agent_router",
    "configure_agent_embedding",
    "delete_agent_session",
    "get_agent_repo",
]

agent_router = APIRouter(prefix="/api/v1/agent", tags=["AI Agent"])
agent_router.include_router(memory_router)
logger = logging.getLogger(__name__)


@agent_router.post("/sessions", response_model=AgentSessionResponse, status_code=201)
async def create_agent_session(
    repo: AgentRepoDep,
) -> AgentSessionResponse:
    session = await repo.create_session()
    return AgentSessionResponse(session=session)


@agent_router.get("/sessions")
async def list_agent_sessions(
    repo: AgentRepoDep,
) -> list[dict[str, Any]]:
    return await repo.list_sessions_with_meta()


@agent_router.delete("/sessions/{session_id}")
async def delete_agent_session(
    session_id: UUID,
    repo: AgentRepoDep,
) -> dict[str, bool]:
    deleted = await repo.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return {"deleted": True}


@agent_router.get("/sessions/{session_id}/messages", response_model=list[AgentMessage])
async def list_agent_messages(
    session_id: UUID, repo: AgentRepoDep
) -> list[AgentMessage]:
    if await repo.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return await repo.list_messages(session_id)


@agent_router.get(
    "/sessions/{session_id}/tool-calls", response_model=list[AgentToolCall]
)
async def list_agent_tool_calls(
    session_id: UUID, repo: AgentRepoDep
) -> list[AgentToolCall]:
    """Return structured results so historical conversations can restore job cards."""

    if await repo.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return await repo.list_tool_calls(session_id)


@agent_router.post("/sessions/{session_id}/messages/stream")
async def send_agent_message_stream(
    session_id: UUID,
    payload: AgentMessageRequest,
    repo: AgentRepoDep,
    request: Request,
):
    """SSE variant of the message endpoint: tool, approval, text and done
    events are pushed as they happen instead of after the whole turn."""

    session = await repo.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    orchestrator = AgentOrchestrator(repo, resolve_message_deps(request, payload))

    def map_stream_error(error: Exception) -> dict[str, Any]:
        if isinstance(error, ToolError):
            status, detail = public_agent_error(error)
            return {"type": "error", "status": status, "detail": detail}
        logger.exception("Unhandled AI Agent streaming failure", exc_info=error)
        return {
            "type": "error",
            "status": 502,
            "detail": "The AI Agent could not complete this request. Please try again.",
        }

    return async_event_sse(
        orchestrator.process_message_stream(
            session_id,
            payload.content,
            context=(
                payload.context.model_dump(exclude_none=True)
                if payload.context
                else None
            ),
        ),
        on_error=map_stream_error,
    )


@agent_router.get(
    "/sessions/{session_id}/approvals", response_model=list[AgentApproval]
)
async def list_agent_approvals(
    session_id: UUID, repo: AgentRepoDep
) -> list[AgentApproval]:
    if await repo.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return await repo.list_pending_approvals(session_id)


@agent_router.post(
    "/approvals/{approval_id}/decision",
    response_model=AgentApprovalDecisionResult,
)
async def decide_agent_approval(
    approval_id: UUID,
    payload: AgentDecisionRequest,
    repo: AgentRepoDep,
    request: Request,
) -> AgentApprovalDecisionResult:
    approval = await repo.get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    orchestrator = AgentOrchestrator(repo, execution_deps(request))
    try:
        return await orchestrator.decide_approval(approval_id, payload.approved)
    except ToolError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
