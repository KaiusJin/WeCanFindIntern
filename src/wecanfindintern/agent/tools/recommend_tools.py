"""Thin AI Agent tool adapter delegating to the recommendations bounded context."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from typing import Any

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.job_access import (
    dedupe_jobs,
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

logger = logging.getLogger(__name__)


async def tool_recommend_jobs(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    del phase
    parsed = RecommendJobsArgs.model_validate(args)

    async def load_preferences() -> dict[str, str]:
        try:
            return dict(await deps.load_preferences())
        except Exception:  # pragma: no cover - preferences are advisory
            return {}

    profile, preferences, public_tracked, external_tracked = await asyncio.gather(
        deps.profile_repo.get_profile(),
        load_preferences(),
        tracked_public_map(deps),
        tracked_external_map(deps),
    )

    wiki_skills: tuple[str, ...] = ()
    knowledge = deps.services.get("knowledge")
    if knowledge is not None:
        try:
            wiki_skills = tuple(
                skill.display for skill in await knowledge.get_skill_graph() if skill.level >= 1
            )
        except Exception:  # pragma: no cover - the Wiki is advisory here
            logger.warning("Could not load Wiki skills for recommendations", exc_info=True)

    feedback = deps.services.get("feedback")
    model = None
    feedback_version = ""
    if feedback is not None:
        try:
            model = await feedback.recompute_model()
            feedback_version = hashlib.sha256(
                json.dumps(
                    [model.affinities, sorted(model.banned), model.event_count],
                    sort_keys=True,
                    default=str,
                ).encode()
            ).hexdigest()[:16]
        except Exception:  # pragma: no cover - learning is advisory here
            logger.warning("Could not load the feedback model", exc_info=True)

    request = RecommendationRequest(
        source=parsed.source,
        limit=parsed.limit,
        target_roles=tuple(parsed.target_roles),
        locations=tuple(parsed.locations),
        work_modes=tuple(parsed.work_modes),
        exclude_tracked=parsed.exclude_tracked,
        use_semantic_retrieval=parsed.use_semantic_retrieval,
        use_llm_rerank=parsed.use_llm_rerank,
    )
    result = await recommend_jobs(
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
        wiki_skills=wiki_skills,
        feedback_model=model,
        feedback_version=feedback_version,
    )
    if result.get("ok"):
        data = result.setdefault("data", {})
        data["recommendations"] = dedupe_jobs(list(data.get("recommendations") or []))
    if feedback is not None and result.get("ok"):
        data = result.setdefault("data", {})
        try:
            data["request_id"] = await feedback.repo.record_recommendation_request(
                surface="assistant", ranker_version=RECOMMENDATION_RANKING_VERSION
            )
        except Exception:  # pragma: no cover - telemetry must not break replies
            logger.warning("Could not record the recommendation request", exc_info=True)
    return result
