"""Hybrid job recommendation and indexing vertical slice."""

from wecanfindintern.catalog.features.recommend_jobs.cache import (
    RecommendationCache,
    recommendation_cache,
)
from wecanfindintern.catalog.features.recommend_jobs.rerank import rerank_with_llm
from wecanfindintern.catalog.features.recommend_jobs.scoring import (
    ScoredCandidate,
    enforce_company_diversity,
    expand_target_roles,
    is_expired,
    score_candidate,
    target_role_matches,
)

__all__ = [
    "RecommendationCache",
    "ScoredCandidate",
    "enforce_company_diversity",
    "expand_target_roles",
    "is_expired",
    "recommendation_cache",
    "rerank_with_llm",
    "score_candidate",
    "target_role_matches",
]
