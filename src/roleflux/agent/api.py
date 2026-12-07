"""REST + SSE endpoints for the AI Agent: sessions, turns, workflows."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from roleflux.agent.conversation.turn import handle_message, handle_resume, handle_start
from roleflux.agent.dependencies import (
    AgentRepoDep,
    activate_embedding_config,
    build_agent_deps,
    get_agent_repo,
    get_turn_manager,
    get_workflow_driver,
)
from roleflux.agent.models import (
    AgentEmbeddingConfigRequest,
    AgentMessage,
    AgentMessageRequest,
    AgentResumeRequest,
    AgentSessionResponse,
    AgentTurn,
    AgentTurnStarted,
    AgentWorkflow,
    AgentWorkflowStartRequest,
)
from roleflux.agent.runtime.context import RunContext
from roleflux.agent.runtime.events import language_of
from roleflux.agent.runtime.manager import TurnBusyError
from roleflux.llm.embeddings import EmbeddingConfig
from roleflux.llm.warmup import warm_ollama
from roleflux.platform.sse import async_event_sse

__all__ = ["agent_router", "configure_agent_embedding", "get_agent_repo"]

agent_router = APIRouter(prefix="/api/v1/agent", tags=["AI Agent"])
logger = logging.getLogger(__name__)


async def _session_or_404(repo, session_id: UUID):
    session = await repo.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Agent session not found")
    return session


async def _workflow_or_404(repo, workflow_id: UUID) -> AgentWorkflow:
    workflow = await repo.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


async def _session_language(repo, workflow: AgentWorkflow) -> str:
    """The language the user last wrote in, else the language of the workflow title."""

    for message in reversed(await repo.list_messages(workflow.session_id, limit=20)):
        if message.role == "user" and message.content.strip():
            return language_of(message.content)
    return language_of(workflow.title or "")


def _busy(error: TurnBusyError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(error))


# --------------------------------------------------------------------------- sessions


@agent_router.post("/sessions", response_model=AgentSessionResponse, status_code=201)
async def create_agent_session(repo: AgentRepoDep) -> AgentSessionResponse:
    return AgentSessionResponse(session=await repo.create_session())


@agent_router.get("/sessions")
async def list_agent_sessions(repo: AgentRepoDep) -> list[dict[str, Any]]:
    return await repo.list_sessions_with_meta()


@agent_router.delete("/sessions/{session_id}")
async def delete_agent_session(
    session_id: UUID, repo: AgentRepoDep, request: Request
) -> dict[str, bool]:
    thread_ids = await repo.list_session_workflow_ids(session_id)
    if not await repo.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Agent session not found")
    await get_workflow_driver(request).checkpoints.delete_threads(thread_ids)
    return {"deleted": True}


@agent_router.get("/sessions/{session_id}/messages", response_model=list[AgentMessage])
async def list_agent_messages(session_id: UUID, repo: AgentRepoDep) -> list[AgentMessage]:
    await _session_or_404(repo, session_id)
    return await repo.list_messages(session_id)


@agent_router.get("/sessions/{session_id}/workflows", response_model=list[AgentWorkflow])
async def list_session_workflows(
    session_id: UUID, repo: AgentRepoDep, active: bool = False
) -> list[AgentWorkflow]:
    await _session_or_404(repo, session_id)
    return await repo.list_workflows(session_id, active_only=active)


@agent_router.get("/sessions/{session_id}/turn", response_model=AgentTurn | None)
async def running_session_turn(session_id: UUID, repo: AgentRepoDep) -> AgentTurn | None:
    """The turn still running in this session, so a reopened page can reattach."""

    await _session_or_404(repo, session_id)
    return await repo.running_turn(session_id)


@agent_router.post(
    "/sessions/{session_id}/messages", response_model=AgentTurnStarted, status_code=202
)
async def send_agent_message(
    session_id: UUID,
    payload: AgentMessageRequest,
    repo: AgentRepoDep,
    request: Request,
) -> AgentTurnStarted:
    await _session_or_404(repo, session_id)
    deps = build_agent_deps(request, payload)
    driver = get_workflow_driver(request)
    attached = (
        [job.model_dump(exclude_none=True) for job in payload.context.jobs]
        if payload.context
        else []
    )
    ctx = RunContext(deps=deps, repo=repo, session_id=session_id)

    async def work(sink) -> None:
        await handle_message(ctx, sink, driver, content=payload.content, attached=attached)

    try:
        turn = await get_turn_manager(request).start(session_id, "message", work)
    except TurnBusyError as error:
        raise _busy(error) from error
    return AgentTurnStarted(turn_id=turn.id, session_id=session_id)


# --------------------------------------------------------------------------- turns


@agent_router.get("/turns/{turn_id}/events")
async def stream_turn_events(turn_id: UUID, repo: AgentRepoDep, request: Request, after: int = 0):
    if await repo.get_turn(turn_id) is None:
        raise HTTPException(status_code=404, detail="Turn not found")
    return async_event_sse(get_turn_manager(request).events(turn_id, after=after))


@agent_router.post("/turns/{turn_id}/cancel")
async def cancel_turn(turn_id: UUID, request: Request) -> dict[str, bool]:
    return {"cancelled": await get_turn_manager(request).cancel(turn_id)}


# --------------------------------------------------------------------------- workflows


@agent_router.post(
    "/workflows/{workflow_id}/resume", response_model=AgentTurnStarted, status_code=202
)
async def resume_workflow(
    workflow_id: UUID,
    payload: AgentResumeRequest,
    repo: AgentRepoDep,
    request: Request,
) -> AgentTurnStarted:
    workflow = await _workflow_or_404(repo, workflow_id)
    if workflow.status != "waiting" or not workflow.waiting:
        raise HTTPException(status_code=409, detail="This workflow is not waiting for input.")
    if workflow.waiting.get("interrupt_id") != payload.interrupt_id:
        raise HTTPException(status_code=409, detail="That question was already answered.")
    deps = build_agent_deps(request, payload, llm_required=False)
    driver = get_workflow_driver(request)
    ctx = RunContext(deps=deps, repo=repo, session_id=workflow.session_id)
    language = payload.language or await _session_language(repo, workflow)

    async def work(sink) -> None:
        await handle_resume(
            ctx,
            sink,
            driver,
            workflow=workflow,
            interrupt_id=payload.interrupt_id,
            value=payload.value,
            language=language,
        )

    try:
        turn = await get_turn_manager(request).start(workflow.session_id, "resume", work)
    except TurnBusyError as error:
        raise _busy(error) from error
    return AgentTurnStarted(
        turn_id=turn.id, session_id=workflow.session_id, workflow_id=workflow.id
    )


@agent_router.post("/workflows/{workflow_id}/cancel", response_model=AgentWorkflow)
async def cancel_workflow(workflow_id: UUID, repo: AgentRepoDep, request: Request) -> AgentWorkflow:
    workflow = await _workflow_or_404(repo, workflow_id)
    if workflow.status in {"completed", "failed", "cancelled"}:
        return workflow
    deps = build_agent_deps(request)
    ctx = RunContext(deps=deps, repo=repo, session_id=workflow.session_id)
    await get_workflow_driver(request).cancel(ctx, workflow, None)
    return await _workflow_or_404(repo, workflow_id)


@agent_router.post("/workflows/start/{name}", response_model=AgentTurnStarted, status_code=202)
async def start_workflow(
    name: str,
    payload: AgentWorkflowStartRequest,
    repo: AgentRepoDep,
    request: Request,
) -> AgentTurnStarted:
    driver = get_workflow_driver(request)
    if name not in driver.registry:
        raise HTTPException(status_code=404, detail="Unknown workflow")
    if payload.session_id is not None:
        await _session_or_404(repo, payload.session_id)
        session_id = payload.session_id
    else:
        session_id = (await repo.create_session(title=driver.spec(name).title(payload.language))).id
    deps = build_agent_deps(request, payload)
    ctx = RunContext(deps=deps, repo=repo, session_id=session_id)

    async def work(sink) -> None:
        await handle_start(
            ctx, sink, driver, name=name, inputs=payload.input, language=payload.language
        )

    try:
        turn = await get_turn_manager(request).start(session_id, "start", work)
    except TurnBusyError as error:
        raise _busy(error) from error
    return AgentTurnStarted(turn_id=turn.id, session_id=session_id)


# --------------------------------------------------------------------------- embeddings


_embedding_warmups: set[asyncio.Task[Any]] = set()


@agent_router.get("/embedding-status")
async def embedding_status(request: Request) -> dict[str, Any]:
    """How far job indexing and embedding have got with the current model."""

    indexer = getattr(request.app.state, "recommendation_indexer", None)
    if indexer is None:
        return {"state": "unavailable"}
    return await indexer.status()


@agent_router.put("/embedding-config")
async def configure_agent_embedding(
    payload: AgentEmbeddingConfigRequest, request: Request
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
    if config.provider == "Ollama":
        # Start Ollama and load the embedding model before indexing needs it.
        task = asyncio.create_task(
            asyncio.to_thread(warm_ollama, config.model, api_base=config.api_base, embedding=True)
        )
        _embedding_warmups.add(task)
        task.add_done_callback(_embedding_warmups.discard)
    return {
        "configured": True,
        "changed": changed,
        "provider": config.provider,
        "model": config.model,
        "dimensions": config.dimensions,
    }
