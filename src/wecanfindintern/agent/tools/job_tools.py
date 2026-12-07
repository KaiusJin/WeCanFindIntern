"""Public and WaterlooWorks job search, detail, analysis, and comparison tools."""

from __future__ import annotations

import asyncio
from typing import Any

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.job_access import (
    dedupe_jobs,
)
from wecanfindintern.agent.job_access import (
    public_job_summary as _public_job_summary,
)
from wecanfindintern.agent.job_access import (
    resolve_job as _resolve_job,
)
from wecanfindintern.agent.job_access import (
    waterlooworks_job_summary as _ww_job_summary,
)
from wecanfindintern.agent.models import (
    AnalyseJobArgs,
    CompareJobsArgs,
    GetJobDetailsArgs,
    JobReference,
    SearchJobsArgs,
)
from wecanfindintern.catalog.models import JobListFilters
from wecanfindintern.domain.classification import normalize_tag
from wecanfindintern.profile.domain.projections import (
    extract_profile_skills,
    is_early_career_profile,
)
from wecanfindintern.profile.models import UserProfile
from wecanfindintern.recommendations.job_analysis import (
    analysis_for_llm,
    deterministic_job_evidence,
    merge_semantic_analysis,
    semantic_analyse_job,
)
from wecanfindintern.recommendations.scoring import is_expired, score_candidate


def _limit_search_results(
    results: dict[str, list[dict[str, Any]]], *, limit: int
) -> dict[str, list[dict[str, Any]]]:
    """Apply one fair, global result limit across all requested job sources."""

    limited = {source: [] for source in results}
    positions = {source: 0 for source in results}
    selected = 0
    while selected < limit:
        added = False
        for source, items in results.items():
            position = positions[source]
            if position >= len(items):
                continue
            limited[source].append(items[position])
            positions[source] += 1
            selected += 1
            added = True
            if selected >= limit:
                break
        if not added:
            break
    return limited


async def tool_search_jobs(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    parsed = SearchJobsArgs.model_validate(args)
    normalized_category = normalize_tag(parsed.category) if parsed.category else None
    results: dict[str, list[dict[str, Any]]] = {}
    pagination: dict[str, dict[str, Any]] = {}
    used: list[str] = []
    if parsed.source in {"all", "public"}:
        filters = JobListFilters(
            query=parsed.query,
            company=parsed.company,
            city=parsed.city,
            country=parsed.country,
            region=parsed.region,
            skill=parsed.skill,
            category=normalized_category,
            work_modes=parsed.work_modes,
            recruiting_terms=parsed.recruiting_terms,
            posted_after=parsed.posted_after,
            cursor=(parsed.public_cursor or (parsed.cursor if parsed.source == "public" else None)),
            sort_by_relevance=bool(parsed.query),
            limit=parsed.limit,
        )
        page = await deps.job_repo.list_jobs(filters)
        results["public"] = dedupe_jobs([_public_job_summary(item) for item in page.items])
        pagination["public"] = {
            "total": getattr(page, "total_count", len(page.items)),
            "has_more": getattr(page, "has_more", False),
            "next_cursor": getattr(page, "next_cursor", None),
        }
        used.append("public_jobs")
    if parsed.source in {"all", "waterloo_work"}:
        if parsed.recruiting_terms:
            results["waterloo_work"] = []
            pagination["waterloo_work"] = {
                "total": 0,
                "has_more": False,
                "next_cursor": None,
            }
            used.append("waterloo_work")
        else:
            ww = await deps.waterlooworks.list_jobs(
                query=parsed.query,
                company=parsed.company,
                skill=parsed.skill,
                category=normalized_category,
                city=parsed.city,
                region=parsed.region,
                country=parsed.country,
                work_modes=parsed.work_modes,
                posted_after=(parsed.posted_after.isoformat() if parsed.posted_after else None),
                limit=parsed.limit,
                cursor=(
                    parsed.waterloo_cursor
                    or (parsed.cursor if parsed.source == "waterloo_work" else None)
                ),
            )
            results["waterloo_work"] = [_ww_job_summary(item) for item in ww["items"]]
            pagination["waterloo_work"] = {
                "total": ww.get("total_count", len(ww["items"])),
                "has_more": bool(ww.get("has_more")),
                "next_cursor": ww.get("next_cursor"),
            }
            used.append("waterloo_work")
    results = _limit_search_results(results, limit=parsed.limit)
    total = sum(len(items) for items in results.values())
    lines: list[str] = []
    for source, items in results.items():
        for item in items[:10]:
            lines.append(
                f"- [{source}:{item.get('job_id')}] {item.get('title')} at "
                f"{item.get('company') or 'unknown company'} | "
                f"{item.get('location') or 'unknown location'} | "
                f"mode {item.get('work_mode') or 'unknown'} | "
                f"deadline {item.get('application_deadline') or 'none listed'}"
            )
    return {
        "ok": True,
        "data": results,
        "pagination": pagination,
        "used": used,
        "summary": f"Found {total} job(s) matching your criteria.",
        "for_llm": "\n".join(lines) or "No jobs found.",
    }


async def tool_get_job_details(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    parsed = GetJobDetailsArgs.model_validate(args)
    job = await _resolve_job(JobReference(job_id=parsed.job_id, source=parsed.source), deps)
    if job is None:
        raise ToolError("job_not_found", f"Job {parsed.source}:{parsed.job_id} was not found.")
    return {
        "ok": True,
        "data": job,
        "used": [parsed.source],
        "summary": f"Loaded {job['title']} at {job.get('company') or 'unknown company'}.",
    }


async def tool_analyse_job(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    parsed = AnalyseJobArgs.model_validate(args)

    async def load_preferences() -> dict[str, str]:
        try:
            return dict(await deps.load_preferences())
        except Exception:  # pragma: no cover - preferences are advisory
            return {}

    job, profile, preferences = await asyncio.gather(
        _resolve_job(parsed.job, deps),
        deps.profile_repo.get_profile(),
        load_preferences(),
    )
    if job is None:
        raise ToolError(
            "job_not_found",
            f"Job {parsed.job.source}:{parsed.job.job_id} was not found.",
        )
    analysis = deterministic_job_evidence(
        job_id=parsed.job.job_id,
        source=parsed.job.source,
        job=job,
        profile_skills=_profile_skills_for_comparison(profile),
        preferences=preferences,
        early_career=_is_early_career_for_comparison(profile),
    )
    if not analysis["description_available"]:
        analysis["analysis_status"] = "fallback_missing_jd"
    elif deps.llm_config is None:
        analysis["analysis_status"] = "fallback_unconfigured"
    else:
        try:
            semantic, usage = await asyncio.to_thread(
                semantic_analyse_job,
                job=job,
                profile=profile,
                preferences=preferences,
                llm_config=deps.llm_config,
                deterministic_score=analysis["fit_score"],
                response_language=parsed.response_language,
            )
        except Exception as error:  # Model/validation failures degrade safely.
            analysis["analysis_status"] = "fallback_failed"
            analysis["analysis_error_type"] = type(error).__name__
        else:
            analysis = merge_semantic_analysis(
                analysis,
                semantic,
                provider=deps.llm_config.provider,
                model=deps.llm_config.model_name,
                usage=usage,
            )
    return {
        "ok": True,
        "data": {"analysis": analysis},
        "used": [
            "profile",
            *(["preferences"] if preferences else []),
            parsed.job.source,
            *(["llm_semantic_analysis"] if analysis["analysis_status"] == "completed" else []),
        ],
        "summary": (
            f"Analysed {analysis.get('title') or 'job'} at "
            f"{analysis.get('company') or 'unknown company'}: "
            f"recommendation {analysis['recommendation']} "
            f"({analysis['analysis_status']})."
        ),
        "for_llm": analysis_for_llm(analysis),
    }


def _profile_skills_for_comparison(profile: UserProfile) -> set[str]:
    return extract_profile_skills(profile, lowercase=True)


def _is_early_career_for_comparison(profile: UserProfile) -> bool:
    return is_early_career_profile(profile)


async def tool_compare_jobs(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    """Rank explicit jobs with the same explainable fit signals as recommendations."""

    parsed = CompareJobsArgs.model_validate(args)
    unique_refs: list[JobReference] = []
    seen: set[tuple[str, str]] = set()
    for ref in parsed.jobs:
        key = (ref.source, ref.job_id)
        if key not in seen:
            unique_refs.append(ref)
            seen.add(key)
    if len(unique_refs) < 2:
        raise ToolError(
            "not_enough_jobs",
            "Compare jobs requires at least two distinct job references.",
        )

    async def load_preferences() -> dict[str, str]:
        try:
            return dict(await deps.load_preferences())
        except Exception:  # pragma: no cover - preferences are advisory
            return {}

    resolved_jobs, profile, preferences = await asyncio.gather(
        asyncio.gather(*(_resolve_job(ref, deps) for ref in unique_refs)),
        deps.profile_repo.get_profile(),
        load_preferences(),
    )
    missing = [
        ref.display() for ref, job in zip(unique_refs, resolved_jobs, strict=True) if job is None
    ]
    if missing:
        raise ToolError(
            "job_not_found",
            "Could not compare missing job(s): " + ", ".join(missing),
        )

    skills = _profile_skills_for_comparison(profile)
    early_career = _is_early_career_for_comparison(profile)
    rows: list[dict[str, Any]] = []
    for ref, job in zip(unique_refs, resolved_jobs, strict=True):
        assert job is not None
        scored = score_candidate(
            skills,
            job,
            preferences=preferences,
            early_career=early_career,
        )
        rows.append(
            {
                "job_id": ref.job_id,
                "source": ref.source,
                "title": job.get("title"),
                "company": job.get("company"),
                "location": job.get("location"),
                "work_mode": job.get("work_mode"),
                "application_deadline": job.get("application_deadline"),
                "salary_text": job.get("salary_text"),
                "fit_score": scored.score,
                "matched_skills": scored.matched_skills[:12],
                "matched_signals": scored.signals.get("components", {}),
                "gaps": scored.signals.get("unmatched_requirement_tags", [])[:10],
                "penalties": scored.signals.get("penalties", {}),
                "expired": is_expired(job),
                "description_available": bool(job.get("description")),
            }
        )

    rows.sort(
        key=lambda row: (
            not row["expired"],
            row["fit_score"],
            row["description_available"],
        ),
        reverse=True,
    )
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    winner = rows[0]
    runner_up = rows[1]
    # Expired jobs remain visible for trade-off transparency, but are not a
    # meaningful score-margin comparator for an open-job recommendation.
    margin: int | None = (
        winner["fit_score"] - runner_up["fit_score"]
        if winner["expired"] == runner_up["expired"]
        else None
    )
    evidence_count = sum(bool(row["description_available"]) for row in rows)
    confidence = (
        "high"
        if margin is not None and margin >= 15 and evidence_count == len(rows)
        else "medium"
        if (margin is not None and margin >= 5 and evidence_count >= 2)
        or (not winner["expired"] and runner_up["expired"])
        else "low"
    )
    close_call = margin is not None and margin < 5
    margin_text = str(margin) if margin is not None else "not comparable (runner-up expired)"
    conclusion = (
        f"Best overall fit: {winner['title']} at {winner.get('company') or 'unknown company'} "
        f"(fit score {winner['fit_score']}; margin {margin_text})."
    )
    decision_reasons = []
    if winner["matched_skills"]:
        decision_reasons.append("Matches profile skills: " + ", ".join(winner["matched_skills"]))
    if not winner["expired"] and runner_up["expired"]:
        decision_reasons.append("The runner-up is expired; this role is still actionable.")
    if not decision_reasons:
        decision_reasons.append(
            "It has the strongest available fit signals, though direct evidence is limited."
        )
    lines = [conclusion]
    for row in rows:
        lines.append(
            f"#{row['rank']} [{row['source']}:{row['job_id']}] {row['title']} at "
            f"{row.get('company') or 'unknown company'} | fit {row['fit_score']} | "
            f"skills {', '.join(row['matched_skills']) or 'none'} | "
            f"gaps {', '.join(row['gaps']) or 'none'} | location "
            f"{row.get('location') or 'unknown'} | mode {row.get('work_mode') or 'unknown'} | "
            f"deadline {row.get('application_deadline') or 'unknown'} | "
            f"salary {row.get('salary_text') or 'unknown'} | "
            f"description {'available' if row['description_available'] else 'missing'}"
        )
    if close_call:
        lines.append(
            "This is a close call; the winner is tentative and the final choice should "
            "weigh the user's priorities and unknown compensation/team details."
        )
    return {
        "ok": True,
        "data": {
            "recommended_job": {
                "job_id": winner["job_id"],
                "source": winner["source"],
                "title": winner["title"],
                "company": winner["company"],
            },
            "ranked_jobs": rows,
            "score_margin": margin,
            "close_call": close_call,
            "confidence": confidence,
            "decision_reasons": decision_reasons,
            "comparison_version": "compare.v1",
        },
        "used": [
            "profile",
            *(["preferences"] if preferences else []),
            *sorted({ref.source for ref in unique_refs}),
        ],
        "summary": conclusion,
        "for_llm": "\n".join(lines),
    }
