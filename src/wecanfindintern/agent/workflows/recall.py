"""Candidate recall shared by workflows: public catalog + WaterlooWorks, one shape.

Keyword recall (catalog FTS + WaterlooWorks ``list_jobs``) always runs. When an
embedding provider is configured, ``scoped_recall`` adds vector recall (§6.2):
the Wiki query vector, moved by Rocchio toward liked and away from disliked
jobs, searched in the recommendations index. Vector hits pass the same hard
``SearchScope`` filter as the ranker before they are merged.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.catalog.models import JobListFilters
from wecanfindintern.feedback.domain.learner import BASE_WEIGHTS, rocchio_adjust
from wecanfindintern.feedback.models import InteractionEventRecord
from wecanfindintern.recommendations.repository import RecommendationFilters
from wecanfindintern.recommendations.scoped import SearchScope, matches_hard_scope

logger = logging.getLogger(__name__)

# Explicit taste signals only; opens, dwell and impressions are too noisy for Rocchio.
ROCCHIO_EVENT_TYPES = ("save", "unsave", "apply", "more_like", "less_like", "dismiss")
ROCCHIO_EVENT_LIMIT = 500
ROCCHIO_MAX_EXAMPLES = 50
ROCCHIO_HALF_LIFE_DAYS = 30.0
VECTOR_MIN_SIMILARITY = 0.2


def normalize_candidate(job: dict[str, Any], source: str) -> dict[str, Any]:
    """Give every job ``source``, ``job_id``, ``company`` and ``location`` keys."""

    item = dict(job)
    item["source"] = source
    item["job_id"] = str(
        job.get("job_id") or job.get("source_job_id") or job.get("id") or ""
    ).strip()
    item["company"] = job.get("company") or job.get("company_name") or job.get("organization") or ""
    location = job.get("location")
    if isinstance(location, dict):
        item["location"] = location.get("text") or location.get("city") or ""
        item.setdefault("region_code", location.get("region_code"))
    else:
        item["location"] = location or job.get("location_text") or ""
    return item


async def recall_jobs(
    deps: AgentDeps,
    *,
    query: str | None,
    sources: list[str] | tuple[str, ...] = ("public", "waterloo_work"),
    limit: int = 100,
    with_description: bool = False,
    location: str | None = None,
) -> list[dict[str, Any]]:
    """Newest jobs matching ``query`` (FTS syntax, OR allowed) from each source.

    ``location`` is a substring of the location text, applied inside the query so
    a narrow place is not lost among the newest jobs elsewhere.
    """

    candidates: list[dict[str, Any]] = []
    if "public" in sources:
        page = await deps.job_repo.list_jobs(
            JobListFilters(
                query=query or None,
                location=location or None,
                limit=limit,
                # bm25 weights titles 10x: title matches must not drown in newer
                # postings that only mention the words in their description.
                sort="relevance" if query else "newest",
            )
        )
        for row in page.items:
            item = row.model_dump(mode="json")
            if with_description:
                detail = await deps.job_repo.get_job(UUID(str(row.id)))
                if detail is not None:
                    item = detail.model_dump(mode="json")
            candidates.append(normalize_candidate(item, "public"))
    if "waterloo_work" in sources and deps.waterlooworks is not None:
        try:
            result = await deps.waterlooworks.list_jobs(
                query=query or None,
                location=location or None,
                limit=limit,
                include_description=with_description,
            )
        except Exception:
            logger.warning("WaterlooWorks recall failed", exc_info=True)
            result = {}
        for row in result.get("items") or []:
            candidates.append(normalize_candidate(row, "waterloo_work"))
    return [item for item in candidates if item["job_id"]]


async def recall_in_locations(
    deps: AgentDeps,
    *,
    query: str | None,
    sources: list[str] | tuple[str, ...],
    locations: list[str],
    limit: int = 100,
) -> list[dict[str, Any]]:
    """One recall per location (up to five), merged without duplicates."""

    if not locations:
        return await recall_jobs(deps, query=query, sources=sources, limit=limit)
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for location in locations[:5]:
        for job in await recall_jobs(
            deps, query=query, sources=sources, limit=limit, location=location
        ):
            merged.setdefault((job["source"], job["job_id"]), job)
    return list(merged.values())


def rocchio_examples(
    events: Iterable[InteractionEventRecord],
    *,
    now: datetime | None = None,
    max_examples: int = ROCCHIO_MAX_EXAMPLES,
) -> tuple[dict[tuple[str, str], float], dict[tuple[str, str], float]]:
    """Liked and disliked jobs with decayed weights, from explicit feedback events.

    Each job's events are summed with ``BASE_WEIGHTS`` (30-day half-life), so a
    save followed by unsave or less-like nets out. Positive totals are liked
    jobs, negative totals disliked ones; the strongest ``max_examples`` of each
    are kept.
    """

    ref = now or datetime.now(UTC)
    totals: dict[tuple[str, str], float] = {}
    for event in events:
        weight = BASE_WEIGHTS.get(event.event_type, 0.0)
        if event.event_type not in ROCCHIO_EVENT_TYPES or weight == 0.0 or not event.job_id:
            continue
        ts = event.occurred_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        age_days = max(0.0, (ref - ts).total_seconds() / 86400.0)
        key = (event.job_source, event.job_id)
        totals[key] = totals.get(key, 0.0) + weight * 0.5 ** (age_days / ROCCHIO_HALF_LIFE_DAYS)

    def _top(items: list[tuple[tuple[str, str], float]]) -> dict[tuple[str, str], float]:
        items.sort(key=lambda item: item[1], reverse=True)
        return dict(items[:max_examples])

    pos = _top([(k, v) for k, v in totals.items() if v > 0])
    neg = _top([(k, -v) for k, v in totals.items() if v < 0])
    return pos, neg


async def taste_query_vector(deps: AgentDeps) -> list[float] | None:
    """Wiki query vector adjusted by Rocchio, or ``None`` without embeddings."""

    config = deps.embedding_config
    knowledge = deps.services.get("knowledge")
    if config is None or knowledge is None:
        return None
    query_vec = await knowledge.candidate_query_vector(config)
    if not query_vec:
        return None
    feedback = deps.services.get("feedback")
    if feedback is None or deps.recommendation_repo is None:
        return query_vec
    try:
        events = await feedback.list_events(
            limit=ROCCHIO_EVENT_LIMIT, event_types=list(ROCCHIO_EVENT_TYPES)
        )
        pos, neg = rocchio_examples(events)
        if not pos:
            return query_vec
        vectors = await deps.recommendation_repo.document_embeddings([*pos, *neg], config)
    except Exception:
        logger.warning("Rocchio adjustment skipped", exc_info=True)
        return query_vec
    return rocchio_adjust(
        query_vec,
        pos_vectors=[(vectors[key], w) for key, w in pos.items() if key in vectors],
        neg_vectors=[(vectors[key], w) for key, w in neg.items() if key in vectors],
    )


async def vector_recall(
    deps: AgentDeps,
    *,
    scope: SearchScope,
    banned: set[tuple[str, str]] | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """In-scope nearest jobs to the taste vector; empty without an embedding provider."""

    config = deps.embedding_config
    repo = deps.recommendation_repo
    if config is None or repo is None:
        return []
    query_vec = await taste_query_vector(deps)
    if not query_vec:
        return []
    filters = RecommendationFilters(locations=tuple(scope.locations))
    hits: list[dict[str, Any]] = []
    for source in scope.sources:
        try:
            rows = await repo.semantic_recall(
                source=source,
                query_embedding=query_vec,
                embedding_config=config,
                limit=limit,
                filters=filters,
                min_similarity=VECTOR_MIN_SIMILARITY,
            )
        except Exception:
            logger.warning("Vector recall failed for %s", source, exc_info=True)
            continue
        for row in rows:
            item = normalize_candidate(row, source)
            if item["job_id"] and matches_hard_scope(item, scope, banned=banned):
                hits.append(item)
    return hits


def merge_recall(
    keyword: list[dict[str, Any]], vector: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keyword hits first, then vector-only hits; one entry per ``(source, job_id)``.

    A job found both ways keeps its keyword row and gains ``semantic_score``;
    ``retrieval_sources`` records which recalls found it.
    """

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for job in keyword:
        item = dict(job)
        item["retrieval_sources"] = ["full_text"]
        merged.setdefault((item["source"], item["job_id"]), item)
    for job in vector:
        key = (job["source"], job["job_id"])
        existing = merged.get(key)
        if existing is None:
            item = dict(job)
            item["retrieval_sources"] = ["vector"]
            merged[key] = item
        elif "vector" not in existing["retrieval_sources"]:
            existing["retrieval_sources"].append("vector")
            if job.get("semantic_score") is not None:
                existing["semantic_score"] = job["semantic_score"]
    return list(merged.values())


async def scoped_recall(
    deps: AgentDeps,
    *,
    query: str | None,
    scope: SearchScope,
    banned: set[tuple[str, str]] | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Keyword recall merged with in-scope vector recall (§6.2)."""

    keyword = await recall_in_locations(
        deps, query=query, sources=scope.sources, locations=scope.locations, limit=limit
    )
    if deps.embedding_config is None:
        return keyword
    try:
        vector = await vector_recall(deps, scope=scope, banned=banned, limit=limit)
    except Exception:
        logger.warning("Vector recall failed; using keyword recall only", exc_info=True)
        return keyword
    return merge_recall(keyword, vector)
