"""Skill evidence from the resume Profile, merged under the Wiki skill graph."""

from __future__ import annotations

from typing import Any

from wecanfindintern.domain.skills import skill_key
from wecanfindintern.knowledge.models import KnowledgeSkill


def _names(entries: Any) -> list[str]:
    names: list[str] = []
    for entry in entries or []:
        value = entry.get("name") if isinstance(entry, dict) else getattr(entry, "name", entry)
        if isinstance(value, str) and value.strip():
            names.append(value.strip())
    return names


def _used_skills(sections: Any) -> list[str]:
    names: list[str] = []
    for entry in sections or []:
        skills = entry.get("skills") if isinstance(entry, dict) else getattr(entry, "skills", [])
        names.extend(str(item).strip() for item in skills or [] if str(item).strip())
    return names


def _field(profile: Any, name: str) -> Any:
    if profile is None:
        return []
    return profile.get(name) if isinstance(profile, dict) else getattr(profile, name, [])


def merge_profile_skills(graph: list[KnowledgeSkill], profile: Any) -> list[KnowledgeSkill]:
    """Wiki skills first; Profile adds the skills the Wiki does not know yet.

    A skill used in a work entry or project counts as level 2 with evidence; one
    only listed in the skills section counts as level 1 without evidence.
    """

    merged = {skill.skill_key: skill for skill in graph}
    used = _used_skills(_field(profile, "work_experience")) + _used_skills(
        _field(profile, "projects")
    )
    for name in used:
        key = skill_key(name)
        if key and key not in merged:
            merged[key] = KnowledgeSkill(
                skill_key=key, display=name, category="profile", level=2, evidence_count=1
            )
    for name in _names(_field(profile, "skills")):
        key = skill_key(name)
        if key and key not in merged:
            merged[key] = KnowledgeSkill(
                skill_key=key, display=name, category="profile", level=1, evidence_count=0
            )
    return list(merged.values())
