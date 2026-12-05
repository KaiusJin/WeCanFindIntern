"""Pure domain merge and diff rules for UserProfile updates."""

from __future__ import annotations

from typing import Any

from wecanfindintern.profile.models import ProfileBasics, ProfilePayload, UserProfile

PROFILE_SECTIONS = (
    "education",
    "work_experience",
    "projects",
    "skills",
    "certifications",
    "languages",
    "awards",
)


def basics_diff(current: UserProfile, proposed: ProfilePayload) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for field in ProfileBasics.model_fields:
        old = getattr(current.basics, field)
        new = getattr(proposed.basics, field)
        if old != new:
            changes.append({"section": "basics", "field": field, "old": old, "new": new})
    return changes


def section_diff(current: UserProfile, proposed: ProfilePayload) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    current_skills = sorted(s.name for s in current.skills)
    proposed_skills = sorted(s.name for s in proposed.skills)
    if current_skills != proposed_skills:
        changes.append(
            {"section": "skills", "field": "skills", "old": current_skills, "new": proposed_skills}
        )
    current_edu = [e.institution for e in current.education]
    proposed_edu = [e.institution for e in proposed.education]
    if current_edu != proposed_edu:
        changes.append(
            {
                "section": "education",
                "field": "institutions",
                "old": current_edu,
                "new": proposed_edu,
            }
        )
    current_work = [f"{e.company} / {e.title}" for e in current.work_experience]
    proposed_work = [f"{e.company} / {e.title}" for e in proposed.work_experience]
    if current_work != proposed_work:
        changes.append(
            {
                "section": "work_experience",
                "field": "entries",
                "old": current_work,
                "new": proposed_work,
            }
        )
    current_projects = [p.name for p in current.projects]
    proposed_projects = [p.name for p in proposed.projects]
    if current_projects != proposed_projects:
        changes.append(
            {
                "section": "projects",
                "field": "names",
                "old": current_projects,
                "new": proposed_projects,
            }
        )
    return changes


def merge_profile(current: UserProfile, proposed: ProfilePayload) -> ProfilePayload:
    """Merge a partial update payload onto the current profile.

    Sections explicitly provided replace the current section; other sections and
    unspecified basics fields are preserved.
    """

    merged = current.model_dump(mode="json")
    for section in PROFILE_SECTIONS:
        if section in proposed.model_fields_set:
            merged[section] = [item.model_dump(mode="json") for item in getattr(proposed, section)]
    if "basics" in proposed.model_fields_set:
        basics = proposed.basics
        for field, value in basics.model_dump(mode="json").items():
            if field in basics.model_fields_set:
                merged["basics"][field] = value
    return ProfilePayload.model_validate(merged)
