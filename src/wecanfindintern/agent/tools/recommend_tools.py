"""Thin AI Agent tool adapter delegating to the recommendations bounded context."""

from __future__ import annotations

import asyncio
from typing import Any

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.job_access import (
    tracked_external_map,
    tracked_public_map,
)
from wecanfindintern.agent.models import RecommendJobsArgs
from wecanfindintern.recommendations.service import (
    RECOMMENDATION_RANKING_VERSION,
    RecommendationRequest,
    recommend_jobs,
)

__all__ = ["RECOMMENDATION_RANKING_VERSION", "tool_recommend_jobs"]


async def tool_recommend_jobs(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    del phase
    parsed = RecommendJobsArgs.model_validate(args)

    async def load_preferences() -> dict[str, str]:
        if deps.memory is None:
            return {}
        try:
            return await deps.memory.get_preferences()
        except Exception:  # pragma: no cover - preferences are advisory
            return {}

    profile, preferences, public_tracked, external_tracked = await asyncio.gather(
        deps.profile_repo.get_profile(),
        load_preferences(),
        tracked_public_map(deps),
        tracked_external_map(deps),
    )

    request = RecommendationRequest(
        source=parsed.source,
        limit=parsed.limit,
        target_roles=tuple(parsed.target_roles),
        locations=tuple(parsed.locations),
        work_modes=tuple(parsed.work_modes),
        opportunity_types=tuple(parsed.opportunity_types),
        exclude_tracked=parsed.exclude_tracked,
        use_semantic_retrieval=parsed.use_semantic_retrieval,
        use_llm_rerank=parsed.use_llm_rerank,
    )
    return await recommend_jobs(
        request,
        profile=profile,
        preferences=preferences,
        public_tracked=public_tracked,
        external_tracked=external_tracked,
        job_repo=deps.job_repo,
        waterlooworks=deps.waterlooworks,
        recommendation_repo=deps.recommendation_repo,
        embedding_config=deps.embedding_config,
        llm_config=deps.llm_config,
    )
