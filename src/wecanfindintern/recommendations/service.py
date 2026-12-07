"""Application service for multi-source job recommendations."""

from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from wecanfindintern.catalog.models import JobDetail, JobListFilters, JobListItem
from wecanfindintern.domain.classification import normalize_for_matching
from wecanfindintern.domain.location import clean_location_display
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.domain.learner import LearnedFeedbackModel
from wecanfindintern.llm.config import LlmConfig
from wecanfindintern.llm.embeddings import (
    EmbeddingConfig,
    EmbeddingGateway,
)
from wecanfindintern.profile.domain.projections import (
    extract_profile_skills,
    format_education_stage,
    is_early_career_profile,
)
from wecanfindintern.profile.models import UserProfile
from wecanfindintern.recommendations import (
    enforce_company_diversity,
    expand_target_roles,
    is_expired,
    recommendation_cache,
    rerank_with_llm,
    score_candidate,
    target_role_matches,
)
from wecanfindintern.recommendations.cache import build_cache_key
from wecanfindintern.recommendations.documents import build_profile_query
from wecanfindintern.recommendations.repository import (
    RecommendationFilters,
    RecommendationRepository,
)
from wecanfindintern.recommendations.scoped import is_banned, learned_adjustment
from wecanfindintern.recommendations.scoring import ScoredCandidate
from wecanfindintern.waterlooworks.domain.boards import resolve_waterloo_opportunity_type

RECOMMENDATION_RANKING_VERSION = "recommend.v5"

_PREFERENCE_FEATURES = {
    "TARGET_ROLES": "role_family",
    "TARGET_LOCATIONS": "location",
    "WORK_MODE": "work_mode",
}


@dataclass(frozen=True, slots=True)
class RecommendationRequest:
    source: str = "all"
    limit: int = 10
    target_roles: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    work_modes: tuple[str, ...] = ()
    opportunity_types: tuple[str, ...] = ()
    exclude_tracked: bool = True
    use_semantic_retrieval: bool = True
    use_llm_rerank: bool = True


def _cap_candidates_by_source(
    candidates: list[dict[str, Any]], *, limit: int
) -> list[dict[str, Any]]:
    if len(candidates) <= limit:
        return candidates

    def rank_key(candidate: dict[str, Any]) -> tuple[float, str]:
        return (
            float((candidate.get("retrieval") or {}).get("rrf_score", 0)),
            candidate.get("date_posted") or "",
        )

    groups: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        groups.setdefault(candidate.get("source") or "unknown", []).append(candidate)
    for values in groups.values():
        values.sort(key=rank_key, reverse=True)
    if len(groups) == 1:
        return next(iter(groups.values()))[:limit]

    selected: list[dict[str, Any]] = []
    quota = max(1, limit // len(groups))
    leftovers: list[dict[str, Any]] = []
    for values in groups.values():
        selected.extend(values[:quota])
        leftovers.extend(values[quota:])
    leftovers.sort(key=rank_key, reverse=True)
    selected.extend(leftovers[: max(0, limit - len(selected))])
    return selected[:limit]


def _preference_matches(preferences: dict[str, str], candidate: dict[str, Any]) -> list[str]:
    """Return stated preferences this candidate satisfies (boost signals)."""

    matches: list[str] = []
    location = (candidate.get("location_text") or "").lower()
    work_mode = (candidate.get("work_mode") or "").lower()

    target_locations = preferences.get("TARGET_LOCATIONS", "").strip()
    if target_locations:
        for token in (part.strip().lower() for part in target_locations.split(",")):
            if token and token in location:
                matches.append(f"location {token.title()}")
                break

    target_roles = preferences.get("TARGET_ROLES", "").strip()
    roles = [part.strip() for part in target_roles.split(",") if part.strip()]
    if roles and target_role_matches(candidate.get("title"), roles):
        matches.append(f"role {roles[0].title()}")

    work_mode_pref = preferences.get("WORK_MODE", "").strip().upper()
    if work_mode_pref and work_mode_pref != "ANY" and work_mode:
        if work_mode_pref == "ONSITE" and work_mode in {"onsite", "in_person"}:
            matches.append("work mode in-person")
        elif work_mode == work_mode_pref.lower():
            matches.append(f"work mode {work_mode_pref.lower()}")
    return matches


async def _load_library_version(
    job_repo: Any, recommendation_repo: RecommendationRepository | None
) -> str:
    jobs_version = await job_repo.jobs_library_version()
    if recommendation_repo is None:
        return jobs_version
    try:
        rag_version = await recommendation_repo.corpus_version()
    except Exception:
        rag_version = "unavailable"
    return f"{jobs_version}|rag:{rag_version}"


async def recommend_jobs(
    request: RecommendationRequest,
    *,
    profile: UserProfile,
    preferences: dict[str, str],
    public_tracked: dict[str, Any],
    external_tracked: dict[str, Any],
    job_repo: Any,
    waterlooworks: Any,
    recommendation_repo: RecommendationRepository | None = None,
    embedding_config: EmbeddingConfig | None = None,
    llm_config: LlmConfig | None = None,
    wiki_skills: tuple[str, ...] = (),
    feedback_model: LearnedFeedbackModel | None = None,
    feedback_version: str = "",
) -> dict[str, Any]:
    """Recall, score, diversify, and optionally LLM-rerank recommended jobs.

    ``wiki_skills`` extend the Profile skills; ``feedback_model`` adds learned
    affinity points and drops banned companies or roles.
    """

    started = time.perf_counter()
    library_version = await _load_library_version(job_repo, recommendation_repo)
    skills = extract_profile_skills(profile, lowercase=True)
    skills |= {skill.strip().lower() for skill in wiki_skills if skill and skill.strip()}
    model = feedback_model or LearnedFeedbackModel()
    effective_preferences = dict(preferences)
    if request.target_roles:
        effective_preferences["TARGET_ROLES"] = ", ".join(request.target_roles)
    if request.locations:
        effective_preferences["TARGET_LOCATIONS"] = ", ".join(request.locations)
    if len(request.work_modes) == 1:
        effective_preferences["WORK_MODE"] = request.work_modes[0].upper()

    tracked_fingerprint = hashlib.sha256(
        "\x1f".join(
            sorted(
                [f"public:{key}:{value}" for key, value in public_tracked.items()]
                + [f"waterloo:{key}:{value}" for key, value in external_tracked.items()]
            )
        ).encode("utf-8")
    ).hexdigest()
    resolved_embedding_config = (
        embedding_config or EmbeddingConfig.from_env() if request.use_semantic_retrieval else None
    )
    cache_key = build_cache_key(
        profile_updated_at=profile.updated_at.isoformat(),
        tracked_fingerprint=tracked_fingerprint,
        preferences=effective_preferences,
        library_version=library_version,
        limit=request.limit,
        source=request.source,
        request_filters={
            "ranking_version": RECOMMENDATION_RANKING_VERSION,
            "target_roles": request.target_roles,
            "locations": request.locations,
            "work_modes": request.work_modes,
            "opportunity_types": request.opportunity_types,
            "wiki_skills": sorted(skills),
            "feedback_version": feedback_version,
        },
        embedding_profile=(
            resolved_embedding_config.version if resolved_embedding_config else "lexical"
        ),
        llm_profile=(
            f"{llm_config.provider}:{llm_config.model_name}"
            if llm_config is not None and request.use_llm_rerank
            else "no-rerank"
        ),
        use_semantic_retrieval=request.use_semantic_retrieval,
        use_llm_rerank=request.use_llm_rerank,
        exclude_tracked=request.exclude_tracked,
    )
    cached = recommendation_cache.get(cache_key)
    if cached is not None:
        cached["data"]["cache_hit"] = True
        cached["data"]["timings_ms"] = {"total": round((time.perf_counter() - started) * 1000, 1)}
        return cached

    recall_started = time.perf_counter()
    used: list[str] = ["profile"]
    candidate_limit = max(120, request.limit * 12)
    candidates: list[dict[str, Any]] = []
    requested_sources = ["public", "waterloo_work"] if request.source == "all" else [request.source]
    retrieval_modes = {source: "recent_fallback" for source in requested_sources}
    retrieval_filters = RecommendationFilters(
        target_roles=expand_target_roles(list(request.target_roles)),
        locations=request.locations,
        work_modes=request.work_modes,
        opportunity_types=request.opportunity_types,
    )
    public_filters = replace(retrieval_filters, opportunity_types=())
    query_text = build_profile_query(profile, effective_preferences)
    embedding: list[float] | None = None
    embedding_ready = {source: False for source in requested_sources}
    if recommendation_repo is not None and request.use_semantic_retrieval:
        try:
            if resolved_embedding_config is not None:
                readiness = await asyncio.gather(
                    *(
                        recommendation_repo.has_embeddings(resolved_embedding_config, source=source)
                        for source in requested_sources
                    )
                )
                embedding_ready.update(dict(zip(requested_sources, readiness, strict=True)))
            if resolved_embedding_config is not None and any(embedding_ready.values()):
                embedding = await asyncio.to_thread(
                    EmbeddingGateway(resolved_embedding_config).embed_query, query_text
                )
        except Exception:
            embedding = None

    if request.source in {"all", "public"}:
        exclude_ids = []
        if request.exclude_tracked:
            for value in public_tracked:
                try:
                    exclude_ids.append(UUID(value))
                except (TypeError, ValueError):
                    continue
        rows: list[dict[str, Any]] = []
        if recommendation_repo is not None:
            try:
                rows = await recommendation_repo.recall_public(
                    query_text=query_text,
                    skills=sorted(skills),
                    exclude_public_ids=exclude_ids,
                    query_embedding=embedding if embedding_ready.get("public") else None,
                    embedding_config=(
                        resolved_embedding_config if embedding_ready.get("public") else None
                    ),
                    limit=candidate_limit,
                    filters=public_filters,
                )
                if rows:
                    retrieval_modes["public"] = (
                        "hybrid_vector_lexical"
                        if embedding_ready.get("public")
                        else "hybrid_lexical"
                    )
            except Exception:
                rows = []
        if not rows:
            rows = await job_repo.list_jobs_for_recommendation(
                skills=sorted(skills),
                exclude_public_ids=exclude_ids,
                limit=candidate_limit,
                target_roles=list(public_filters.target_roles),
                locations=list(public_filters.locations),
                work_modes=list(public_filters.work_modes),
            )
            retrieval_modes["public"] = "skill_fulltext_fallback"
        if rows:
            for row in rows:
                item: JobListItem = row["item"]
                location = item.location.text if item.location else None
                candidates.append(
                    {
                        "source": "public",
                        "job_id": str(item.id),
                        "title": item.title,
                        "company": item.company_name,
                        "location": location,
                        "location_text": location,
                        "work_mode": item.work_mode,
                        "recruiting_term": (
                            item.recruiting_term.display_name if item.recruiting_term else None
                        ),
                        "date_posted": (item.date_posted.isoformat() if item.date_posted else None),
                        "published_at": item.published_at.isoformat(),
                        "application_deadline": None,
                        "application_url": row.get("url"),
                        "skill_tags": item.skill_tags,
                        "description": row.get("description"),
                        "retrieval": row.get("retrieval") or {},
                        "retrieval_sources": row.get("retrieval_sources")
                        or ["skill_tags", "full_text"],
                    }
                )
        else:
            page = await job_repo.list_jobs(JobListFilters(limit=100))
            details = await asyncio.gather(
                *(job_repo.get_job(item.id) for item in page.items),
                return_exceptions=True,
            )
            for item, detail in zip(page.items, details, strict=True):
                if request.exclude_tracked and str(item.id) in public_tracked:
                    continue
                valid_detail = detail if isinstance(detail, JobDetail) else None
                sources = getattr(valid_detail, "sources", None) or []
                location = item.location.text if item.location else None
                candidates.append(
                    {
                        "source": "public",
                        "job_id": str(item.id),
                        "title": item.title,
                        "company": item.company_name,
                        "location": location,
                        "location_text": location,
                        "work_mode": item.work_mode,
                        "date_posted": (item.date_posted.isoformat() if item.date_posted else None),
                        "published_at": item.published_at.isoformat(),
                        "application_deadline": None,
                        "application_url": (
                            (sources[0].direct_url or sources[0].url) if sources else None
                        ),
                        "skill_tags": item.skill_tags,
                        "description": (
                            valid_detail.description if valid_detail is not None else None
                        ),
                        "retrieval_sources": ["recent_fallback"],
                    }
                )
        used.append("public_jobs")

    if request.source in {"all", "waterloo_work"}:
        waterloo_rows: list[dict[str, Any]] = []
        if recommendation_repo is not None:
            try:
                waterloo_rows = await recommendation_repo.recall_waterloo(
                    query_text=query_text,
                    skills=sorted(skills),
                    exclude_external_ids=(
                        list(external_tracked) if request.exclude_tracked else []
                    ),
                    query_embedding=(embedding if embedding_ready.get("waterloo_work") else None),
                    embedding_config=(
                        resolved_embedding_config if embedding_ready.get("waterloo_work") else None
                    ),
                    limit=min(candidate_limit, 200),
                    filters=retrieval_filters,
                )
                if waterloo_rows:
                    retrieval_modes["waterloo_work"] = (
                        "hybrid_vector_lexical"
                        if embedding_ready.get("waterloo_work")
                        else "hybrid_lexical"
                    )
            except Exception:
                waterloo_rows = []
        if not waterloo_rows:
            ww = await waterlooworks.list_jobs(
                work_modes=list(request.work_modes),
                opportunity_types=list(request.opportunity_types),
                limit=min(max(candidate_limit * 5, 1000), 5000),
                include_description=True,
            )
            waterloo_rows = ww["items"]
            retrieval_modes["waterloo_work"] = "waterloo_recent_fallback"
        for item in waterloo_rows:
            job_id = item.get("source_job_id")
            if request.exclude_tracked and job_id in external_tracked:
                continue
            location = clean_location_display(item.get("location_text"))
            candidates.append(
                {
                    "source": "waterloo_work",
                    "job_id": job_id,
                    "title": item.get("title"),
                    "company": item.get("organization"),
                    "location": location,
                    "location_text": location,
                    "work_mode": item.get("work_mode"),
                    "opportunity_type": resolve_waterloo_opportunity_type(
                        item.get("opportunity_type"), item.get("boards")
                    ),
                    "date_posted": item.get("date_posted"),
                    "application_deadline": item.get("application_deadline"),
                    "application_url": item.get("application_url") or item.get("source_url"),
                    "skill_tags": item.get("skill_tags") or [item.get("division") or ""],
                    "requirement_tags": item.get("requirement_tags") or [],
                    "description": item.get("description"),
                    "retrieval": item.get("retrieval") or {},
                    "retrieval_sources": item.get("retrieval_sources") or ["waterloo_recent"],
                }
            )
        used.append("waterloo_work")

    candidates = _cap_candidates_by_source(candidates, limit=candidate_limit)
    unique_modes = set(retrieval_modes.values())
    retrieval_mode = next(iter(unique_modes)) if len(unique_modes) == 1 else "mixed"
    recall_ms = (time.perf_counter() - recall_started) * 1000

    rank_started = time.perf_counter()
    ranked: list[dict[str, Any]] = []
    early_career = is_early_career_profile(profile)
    explicit_features = {
        feature for key, feature in _PREFERENCE_FEATURES.items() if effective_preferences.get(key)
    }
    for candidate in candidates:
        if not candidate.get("job_id") or is_expired(candidate):
            continue
        features = extract_job_features(candidate)
        if is_banned(features, model):
            continue
        location_text = normalize_for_matching(candidate.get("location") or "")
        if request.target_roles and not target_role_matches(
            candidate.get("title"), list(request.target_roles)
        ):
            continue
        if request.locations and not any(
            normalize_for_matching(location) in location_text for location in request.locations
        ):
            continue
        if request.work_modes and candidate.get("work_mode") not in request.work_modes:
            continue
        if (
            request.opportunity_types
            and candidate.get("source") == "waterloo_work"
            and candidate.get("opportunity_type") not in set(request.opportunity_types)
        ):
            continue
        scored: ScoredCandidate = score_candidate(
            skills,
            candidate,
            preferences=effective_preferences,
            early_career=early_career,
            desired_opportunity_types=set(request.opportunity_types),
        )
        pref_matches = _preference_matches(effective_preferences, candidate)
        learned_points, learned_reason, _ = learned_adjustment(
            features, model, explicit_features=explicit_features
        )
        ranked.append(
            {
                **candidate,
                "score": round(scored.score + learned_points, 2),
                "learned_points": round(learned_points, 2),
                "learned_reason": learned_reason,
                "matched_skills": scored.matched_skills[:12],
                "signals": scored.signals,
                "preference_matches": pref_matches,
                "description_available": bool(candidate.get("description")),
            }
        )
    ranked.sort(
        key=lambda candidate: (
            candidate["score"],
            candidate.get("date_posted") or "",
        ),
        reverse=True,
    )

    llm_rerank_ms = 0.0
    llm_rerank_status = (
        "disabled"
        if not request.use_llm_rerank
        else "unconfigured"
        if llm_config is None
        else "skipped"
    )
    llm_rerank_error_type: str | None = None
    if request.use_llm_rerank and llm_config is not None and len(ranked) > 1:
        llm_started = time.perf_counter()
        outcome = await asyncio.to_thread(
            rerank_with_llm,
            llm_config=llm_config,
            candidates=ranked,
            profile_summary={
                "skills": sorted(skills)[:80],
                "education_stage": format_education_stage(profile),
                "target_roles": effective_preferences.get("TARGET_ROLES", ""),
            },
            preferences=effective_preferences,
            language=effective_preferences.get("ANSWER_LANGUAGE", "the user's language"),
        )
        llm_rerank_ms = (time.perf_counter() - llm_started) * 1000
        llm_rerank_status = outcome.status
        llm_rerank_error_type = outcome.error_type
        if outcome.adjustments:
            for index, adjustment in outcome.adjustments.items():
                ranked[index]["llm_adjustment"] = adjustment
                ranked[index]["llm_reason"] = outcome.reasons.get(index)
            ranked = sorted(
                enumerate(ranked),
                key=lambda pair: (
                    pair[1]["score"] + pair[1].get("llm_adjustment", 0),
                    -pair[0],
                ),
                reverse=True,
            )
            ranked = [candidate for _, candidate in ranked]

    selected = enforce_company_diversity(ranked, limit=request.limit)
    recommendations: list[dict[str, Any]] = []
    for candidate in selected:
        matched = candidate["matched_skills"]
        reasons = []
        if matched:
            reasons.append("Matches your skills: " + ", ".join(matched))
        else:
            reasons.append(
                "Semantic or role relevance found, but direct skill evidence is limited."
            )
        for match in candidate.get("preference_matches") or []:
            reasons.append(f"Matches your stated preference: {match}")
        if candidate.get("learned_reason"):
            reasons.append(candidate["learned_reason"])
        if candidate.get("llm_reason"):
            reasons.append(candidate["llm_reason"])
        if not candidate["description_available"]:
            reasons.append("Job description is incomplete; confidence is reduced.")
        score = candidate["score"] + candidate.get("llm_adjustment", 0)
        if score >= 60 and len(matched) >= 3:
            confidence = "high"
        elif score >= 30 or matched:
            confidence = "medium"
        else:
            confidence = "low"
        public_candidate = {key: value for key, value in candidate.items() if key != "description"}
        recommendations.append(
            {
                **public_candidate,
                "match_score": max(0, min(100, score)),
                "confidence": confidence,
                "matched_signals": [
                    {"signal": name, "value": value}
                    for name, value in (candidate.get("signals", {}).get("components", {})).items()
                    if value > 0
                ],
                "gaps": [
                    {"signal": "requirement", "value": value}
                    for value in candidate.get("signals", {}).get("unmatched_requirement_tags", [])
                ]
                + [
                    {"signal": "penalty", "value": name, "weight": value}
                    for name, value in candidate.get("signals", {}).get("penalties", {}).items()
                ],
                "unknowns": [
                    {"signal": value}
                    for value, unknown in (
                        ("job_description", not candidate["description_available"]),
                        (
                            "application_deadline",
                            not candidate.get("application_deadline"),
                        ),
                    )
                    if unknown
                ],
                "reasons": reasons,
            }
        )
    analysis_targets = [
        {"job_id": recommendation["job_id"], "source": recommendation["source"]}
        for recommendation in recommendations[:2]
    ]
    rank_ms = (time.perf_counter() - rank_started) * 1000
    result = {
        "ok": True,
        "data": {
            "recommendations": recommendations,
            "analysis_targets": analysis_targets,
            "profile_used": {
                "skills": sorted(skills)[:50],
                "completion_percent": profile.completion_percent,
                "early_career": early_career,
            },
            "retrieval_mode": retrieval_mode,
            "retrieval_modes": retrieval_modes,
            "llm_rerank": {
                "status": llm_rerank_status,
                "applied": llm_rerank_status == "applied",
                "error_type": llm_rerank_error_type,
            },
            "corpus_version": library_version,
            "ranking_version": RECOMMENDATION_RANKING_VERSION,
            "cache_hit": False,
            "candidate_counts": {
                "recalled": len(candidates),
                "eligible": len(ranked),
                "returned": len(recommendations),
                "analysis_targets": len(analysis_targets),
            },
            "timings_ms": {
                "recall": round(recall_ms, 1),
                "rank_and_rerank": round(rank_ms, 1),
                "llm_rerank": round(llm_rerank_ms, 1),
                "total": round((time.perf_counter() - started) * 1000, 1),
            },
        },
        "used": used,
        "summary": (
            f"Recommended {len(recommendations)} job(s) based on {len(skills)} Profile and "
            f"Wiki skills"
            + (f" and {model.event_count} feedback events." if model.event_count else ".")
        ),
        "for_llm": "\n".join(
            f"- [{r['source']}:{r['job_id']}] {r['title']} at {r['company'] or 'unknown'} | "
            f"{r.get('location') or 'unknown location'} | "
            f"deadline: {r.get('application_deadline') or 'not specified'} | "
            f"link: {r.get('application_url') or 'not available'} | matched: "
            f"{', '.join(r['matched_skills']) or 'none'} | "
            f"preferences: {', '.join(r.get('preference_matches') or []) or 'none'} | "
            f"{', '.join(r['reasons'])}"
            for r in recommendations
        )
        or "No recommendations available.",
    }
    recommendation_cache.put(cache_key, result)
    return result
