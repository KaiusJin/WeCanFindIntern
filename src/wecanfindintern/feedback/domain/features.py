"""Pure feature snapshot extraction from a job mapping."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from wecanfindintern.domain.roles import role_family, seniority
from wecanfindintern.domain.skills import skill_key
from wecanfindintern.feedback.models import JobFeatureSnapshot


def _clean(value: Any) -> str:
    return str(value or "").strip().lower()


def _extract_skills(job: Mapping[str, Any]) -> list[str]:
    raw = job.get("skills") or job.get("skill_tags") or []
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    seen: list[str] = []
    for item in raw:
        key = skill_key(str(item))
        if key and key not in seen:
            seen.append(key)
    return seen[:20]


def _extract_term(job: Mapping[str, Any]) -> str:
    if job.get("term"):
        return _clean(job["term"])
    season = _clean(job.get("recruiting_season"))
    year = str(job.get("recruiting_year") or "").strip()
    if year and season:
        return f"{year} {season}"
    return year or season


def extract_job_features(job: Mapping[str, Any] | None) -> JobFeatureSnapshot:
    """Build a normalized feature snapshot from any job dictionary."""

    if not job:
        return JobFeatureSnapshot()
    title = str(job.get("title") or "")
    opp_type = _clean(job.get("opportunity_type"))
    company = _clean(job.get("company_normalized") or job.get("company_name") or job.get("company"))
    location = _clean(job.get("location_text") or job.get("location") or job.get("city"))
    region = _clean(job.get("region_code") or job.get("region"))
    work_mode = _clean(job.get("work_mode"))
    return JobFeatureSnapshot(
        company=company,
        role_family=role_family(title),
        seniority=seniority(title, opp_type or None),
        location=location,
        region=region,
        work_mode=work_mode,
        opportunity_type=opp_type,
        skills=_extract_skills(job),
        term=_extract_term(job),
    )
