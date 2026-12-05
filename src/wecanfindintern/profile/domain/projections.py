"""Canonical profile-to-resume text projection shared by AI features."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

_SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|manager|director|architect|head)\b",
    re.IGNORECASE,
)


def extract_profile_skills(profile: Any, *, lowercase: bool = True) -> set[str]:
    """Collect deduplicated skill names from skills, projects, and work experience."""

    def _norm(value: str) -> str:
        cleaned = value.strip()
        return cleaned.lower() if lowercase else cleaned

    skills = {
        _norm(entry.name)
        for entry in (getattr(profile, "skills", None) or [])
        if getattr(entry, "name", None) and entry.name.strip()
    }
    for project in getattr(profile, "projects", None) or []:
        skills.update(_norm(s) for s in (getattr(project, "skills", None) or []) if s and s.strip())
    for work in getattr(profile, "work_experience", None) or []:
        skills.update(_norm(s) for s in (getattr(work, "skills", None) or []) if s and s.strip())
    return {s for s in skills if s}


def is_early_career_profile(profile: Any) -> bool:
    """Return True when the profile represents a student or early-career candidate."""

    education = getattr(profile, "education", None) or []
    work_experience = getattr(profile, "work_experience", None) or []
    if any(
        getattr(entry, "expected_graduation", None) or getattr(entry, "status", None) == "studying"
        for entry in education
    ):
        return True
    has_senior_work = any(
        _SENIOR_TITLE_RE.search(getattr(entry, "title", None) or "")
        for entry in work_experience
    )
    return bool(education) and len(work_experience) <= 3 and not has_senior_work


def format_education_stage(profile: Any) -> str:
    """Format the candidate's latest education entry into a compact stage string."""

    education = getattr(profile, "education", None) or []
    latest = education[-1] if education else None
    if latest is None:
        return ""
    parts = [getattr(latest, "degree", None) or "", getattr(latest, "major", None) or ""]
    graduation = getattr(latest, "graduation_date_text", None) or getattr(
        latest, "graduation_year", None
    )
    if graduation:
        prefix = "expected " if getattr(latest, "expected_graduation", None) else ""
        parts.append(f"{prefix}graduation {graduation}")
    return ", ".join(part for part in parts if part)


def profile_evidence_payload(profile: Any) -> dict[str, Any]:
    """Return matching evidence without exposing private contact details to LLMs."""

    payload = profile.model_dump(mode="json")
    basics = payload.get("basics") or {}
    return {
        "location": {
            key: basics.get(key)
            for key in ("city", "region", "country")
            if basics.get(key)
        },
        "education": payload.get("education") or [],
        "work_experience": payload.get("work_experience") or [],
        "projects": payload.get("projects") or [],
        "skills": payload.get("skills") or [],
        "certifications": payload.get("certifications") or [],
        "languages": payload.get("languages") or [],
        "awards": payload.get("awards") or [],
    }


def profile_resume_text(profile: Any) -> str:
    basics = getattr(profile, "basics", None)
    lines: list[str] = []
    if basics is not None and getattr(basics, "full_name", ""):
        lines.append(basics.full_name)
    if basics is not None:
        lines.extend(
            value
            for value in (
                getattr(basics, "email", None),
                getattr(basics, "phone", None),
                getattr(basics, "linkedin_url", None),
                getattr(basics, "github_url", None),
                getattr(basics, "portfolio_url", None),
            )
            if value
        )

    def append(
        title: str, entries: Iterable[Any], formatter: Callable[[Any], str]
    ) -> None:
        rendered = [formatter(entry) for entry in entries]
        rendered = [row for row in rendered if row]
        if rendered:
            lines.extend(("", title, *rendered))

    def joined(*parts: Any) -> str:
        return " | ".join(str(part) for part in parts if part not in (None, "", []))

    append(
        "Education",
        getattr(profile, "education", []) or [],
        lambda entry: joined(
            entry.institution,
            entry.degree,
            entry.major,
            entry.specialization,
            entry.minor,
            entry.location,
            entry.graduation_date_text,
            entry.gpa,
            *(entry.coursework or []),
        ),
    )
    append(
        "Work Experience",
        getattr(profile, "work_experience", []) or [],
        lambda entry: joined(
            entry.title,
            entry.company,
            entry.location,
            entry.employment_type,
            entry.start_date_text,
            entry.end_date_text,
            entry.description,
            *(entry.skills or []),
        ),
    )
    append(
        "Projects",
        getattr(profile, "projects", []) or [],
        lambda entry: joined(
            entry.name,
            entry.description,
            entry.project_url,
            entry.github_url,
            *(entry.skills or []),
        ),
    )
    append("Skills", getattr(profile, "skills", []) or [], lambda entry: entry.name)
    append(
        "Certifications",
        getattr(profile, "certifications", []) or [],
        lambda entry: joined(
            entry.name,
            entry.issuer,
            entry.issue_date_text,
            entry.expiry_date_text,
            entry.credential_id,
            entry.credential_url,
        ),
    )
    append(
        "Languages",
        getattr(profile, "languages", []) or [],
        lambda entry: joined(entry.name, entry.proficiency),
    )
    append(
        "Awards",
        getattr(profile, "awards", []) or [],
        lambda entry: joined(entry.title, entry.issuer, entry.date_text, entry.description),
    )
    return "\n".join(lines).strip()
