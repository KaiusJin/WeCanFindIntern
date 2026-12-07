"""Hybrid job recommendation and indexing vertical slice."""

from roleflux.recommendations.cache import (
    RecommendationCache,
    recommendation_cache,
)
from roleflux.recommendations.rerank import rerank_with_llm
from roleflux.recommendations.scoring import (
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
