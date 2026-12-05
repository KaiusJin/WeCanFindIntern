"""FastAPI dependency wiring, error mapping, and indexer config bridge for AI Agent."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from wecanfindintern.agent.contracts import AgentDeps, LlmConfig, ToolError
from wecanfindintern.agent.memory.manager import AgentMemoryManager
from wecanfindintern.agent.models import AgentMessageRequest
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.catalog.facade import CatalogFacade
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.llm.providers import SUPPORTED_LLM_PROVIDERS
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.recommendations.embeddings import EmbeddingConfig, EmbeddingGateway
from wecanfindintern.recommendations.repository import RecommendationRepository
from wecanfindintern.tracker.repository import TrackerRepository

logger = logging.getLogger(__name__)


def public_agent_error(error: ToolError) -> tuple[int, str]:
    """Keep provider, parser, and planner internals out of API responses."""

    if error.error_type in {"llm_failed", "planner_invalid_output"}:
        logger.warning(
            "AI Agent request failed internally: error_type=%s error=%s",
            error.error_type,
            error,
        )
        return 502, "The AI model could not complete this request. Please try again."
    if error.error_type == "llm_config_missing":
        return 422, "Please select an AI model and configure its API key in Settings."
    return 422, str(error)


def get_agent_repo(request: Request) -> AgentRepository:
    return AgentRepository(request.app.state.database.user)


AgentRepoDep = Annotated[AgentRepository, Depends(get_agent_repo)]


def get_memory_manager(request: Request) -> AgentMemoryManager:
    return request.app.state.agent_memory


def activate_embedding_config(
    request: Request, config: EmbeddingConfig | None
) -> bool:
    """Apply one UI-selected embedding profile to the resident recommendation indexer."""

    indexer = getattr(request.app.state, "recommendation_indexer", None)
    if indexer is None:
        return False
    updater = getattr(indexer, "update_embedding_config", None)
    if callable(updater):
        return bool(updater(config))
    # Compatibility fallback for lightweight test doubles without update_embedding_config.
    current = indexer.embedder.config if indexer.embedder is not None else None
    if current == config:
        return False
    indexer.embedder = EmbeddingGateway(config) if config is not None else None
    wake = getattr(request.app.state, "recommendation_index_wake", None)
    if wake is not None:
        wake.set()
    return True


def build_agent_deps(
    request: Request,
    *,
    llm_config: LlmConfig | None,
    embedding_config: EmbeddingConfig | None = None,
) -> AgentDeps:
    db = request.app.state.database
    public_job_lookup = getattr(request.app.state, "public_job_lookup", None) or CatalogFacade(
        db.catalog
    )
    return AgentDeps(
        job_repo=JobReadRepository(db.catalog),
        tracker_repo=TrackerRepository(db.user, public_job_lookup=public_job_lookup),
        profile_repo=ProfileRepository(db.user),
        waterlooworks=request.app.state.waterlooworks,
        llm_config=llm_config,
        embedding_config=embedding_config,
        memory=get_memory_manager(request),
        recommendation_repo=RecommendationRepository(db.catalog),
    )


def resolve_message_deps(request: Request, payload: AgentMessageRequest) -> AgentDeps:
    if not payload.provider or payload.provider not in SUPPORTED_LLM_PROVIDERS:
        raise HTTPException(status_code=422, detail="Please select a supported AI provider.")
    if not payload.model_name:
        raise HTTPException(status_code=422, detail="Please select an AI model.")
    if not payload.api_key and payload.provider != "Ollama":
        raise HTTPException(
            status_code=422, detail=f"Missing {payload.provider} API key in AI Settings."
        )
    try:
        embedding_config = EmbeddingConfig.from_values(
            provider=payload.embedding_provider,
            model=payload.embedding_model,
            dimensions=payload.embedding_dimensions,
            api_key=payload.embedding_api_key,
            api_base=payload.embedding_api_base,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if payload.embedding_provider:
        activate_embedding_config(request, embedding_config)
    return build_agent_deps(
        request,
        llm_config=LlmConfig(
            provider=payload.provider,
            model_name=payload.model_name,
            api_key=payload.api_key,
            api_base=payload.api_base,
        ),
        embedding_config=embedding_config,
    )


def execution_deps(request: Request) -> AgentDeps:
    """Dependencies for approval execution (no LLM round-trip needed)."""

    return build_agent_deps(request, llm_config=None)
