"""FastAPI wiring for the AI Agent: repositories, model tiers, runtime objects."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.memory.manager import AgentMemoryManager
from wecanfindintern.agent.models import AgentModelConfig
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime.driver import WorkflowDriver
from wecanfindintern.agent.runtime.manager import TurnManager
from wecanfindintern.catalog.facade import CatalogFacade
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.llm.config import LlmConfig, LlmTiers
from wecanfindintern.llm.embeddings import EmbeddingConfig
from wecanfindintern.llm.providers import (
    SUPPORTED_LLM_PROVIDERS,
    requires_api_key,
    requires_model_name,
)
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.recommendations.repository import RecommendationRepository
from wecanfindintern.tracker.repository import TrackerRepository

logger = logging.getLogger(__name__)


def get_agent_repo(request: Request) -> AgentRepository:
    return AgentRepository(request.app.state.database.user)


AgentRepoDep = Annotated[AgentRepository, Depends(get_agent_repo)]


def get_memory_manager(request: Request) -> AgentMemoryManager:
    return request.app.state.agent_memory


def get_turn_manager(request: Request) -> TurnManager:
    return request.app.state.agent_turns


def get_workflow_driver(request: Request) -> WorkflowDriver:
    return request.app.state.agent_workflows


def activate_embedding_config(request: Request, config: EmbeddingConfig | None) -> bool:
    """Apply one UI-selected embedding profile to the resident recommendation indexer."""

    indexer = getattr(request.app.state, "recommendation_indexer", None)
    if indexer is None:
        return False
    return bool(indexer.update_embedding_config(config))


def _tier(provider: str | None, model: str | None, key: str | None, base: str | None):
    if not provider:
        return None
    if provider not in SUPPORTED_LLM_PROVIDERS:
        raise HTTPException(status_code=422, detail="Please select a supported AI provider.")
    if not model and requires_model_name(provider):
        raise HTTPException(status_code=422, detail="Please select an AI model.")
    if not key and requires_api_key(provider):
        raise HTTPException(status_code=422, detail=f"Missing {provider} API key in AI Settings.")
    return LlmConfig(provider=provider, model_name=model or "", api_key=key or "", api_base=base)


def model_tiers(payload: AgentModelConfig, *, required: bool) -> LlmTiers | None:
    fast = _tier(payload.provider, payload.model_name, payload.api_key, payload.api_base)
    if fast is None:
        if required:
            raise HTTPException(status_code=422, detail="Please select a supported AI provider.")
        return None
    deep = _tier(
        payload.deep_provider,
        payload.deep_model_name,
        payload.deep_api_key,
        payload.deep_api_base,
    )
    return LlmTiers(fast=fast, deep=deep or fast)


def _embedding(request: Request, payload: AgentModelConfig) -> EmbeddingConfig | None:
    try:
        config = EmbeddingConfig.from_values(
            provider=payload.embedding_provider,
            model=payload.embedding_model,
            dimensions=payload.embedding_dimensions,
            api_key=payload.embedding_api_key,
            api_base=payload.embedding_api_base,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if payload.embedding_provider:
        activate_embedding_config(request, config)
    return config


def agent_services(request: Request) -> dict[str, Any]:
    """Context facades registered by the composition root (knowledge, feedback, growth)."""

    return dict(getattr(request.app.state, "agent_services", {}) or {})


def build_agent_deps(
    request: Request,
    payload: AgentModelConfig | None = None,
    *,
    llm_required: bool = True,
) -> AgentDeps:
    db = request.app.state.database
    public_job_lookup = getattr(request.app.state, "public_job_lookup", None) or CatalogFacade(
        db.catalog
    )
    llm = model_tiers(payload, required=llm_required) if payload is not None else None
    embedding = _embedding(request, payload) if payload is not None else None
    services = agent_services(request)
    deps = AgentDeps(
        job_repo=JobReadRepository(db.catalog),
        tracker_repo=TrackerRepository(db.user, public_job_lookup=public_job_lookup),
        profile_repo=ProfileRepository(db.user),
        waterlooworks=request.app.state.waterlooworks,
        llm=llm,
        embedding_config=embedding,
        memory=get_memory_manager(request),
        recommendation_repo=RecommendationRepository(db.catalog),
        services=services,
    )
    preferences = services.get("preferences")
    if preferences is not None:
        deps.load_preferences = preferences
    return deps
