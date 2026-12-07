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


def _location(job: Mapping[str, Any]) -> tuple[str, str]:
    """(display text, region) for flat strings or the catalog's location object."""

    raw = job.get("location")
    if isinstance(raw, Mapping):
        text = raw.get("text") or ", ".join(
            str(part) for part in (raw.get("city"), raw.get("region_code")) if part
        )
        return _clean(text), _clean(raw.get("region_code"))
    text = job.get("location_text") or raw or job.get("city")
    return _clean(text), _clean(job.get("region_code") or job.get("region") or job.get("province"))


def _extract_term(job: Mapping[str, Any]) -> str:
    if job.get("term"):
        return _clean(job["term"])
    recruiting = job.get("recruiting_term")
    if isinstance(recruiting, Mapping):
        return _clean(recruiting.get("display_name"))
    if job.get("application_term"):
        return _clean(job["application_term"])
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
    company = _clean(
        job.get("company_normalized")
        or job.get("company_name")
        or job.get("company")
        or job.get("organization")
    )
    location, region = _location(job)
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
