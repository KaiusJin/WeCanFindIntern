"""Agent recommendation tool package (delegates retrieval & scoring to Catalog)."""

from wecanfindintern.catalog.features.recommend_jobs import (
    RecommendationCache,
    ScoredCandidate,
    enforce_company_diversity,
    expand_target_roles,
    is_expired,
    recommendation_cache,
    rerank_with_llm,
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
