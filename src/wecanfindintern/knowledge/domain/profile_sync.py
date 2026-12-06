"""Deterministic mapping from active Knowledge Wiki claims to Profile sync proposals."""

from __future__ import annotations

from typing import Any

from wecanfindintern.domain.skills import skill_key
from wecanfindintern.knowledge.models import KnowledgeClaim, ProfileSyncChange


def propose_profile_sync(
    claims: list[KnowledgeClaim], profile_payload: dict[str, Any] | None
) -> list[ProfileSyncChange]:
    """Compute a deterministic diff of Wiki skills/identity not yet present in Profile."""

    profile = profile_payload or {}
    existing_skills: set[str] = set()
    for entry in profile.get("skills", []) or []:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("skill") or ""
            items = entry.get("items") or []
            if name:
                existing_skills.add(skill_key(str(name)))
            for item in items:
                existing_skills.add(skill_key(str(item)))
        elif isinstance(entry, str):
            existing_skills.add(skill_key(entry))

    changes: list[ProfileSyncChange] = []
    seen_new_skills: set[str] = set()
    for claim in claims:
        if claim.status != "active":
            continue
        if claim.kind == "skill":
            raw = str(
                claim.attributes.get("display")
                or claim.attributes.get("name")
                or claim.subject_key.removeprefix("skill:")
            ).strip()
            key = skill_key(raw)
            if key and key not in existing_skills and key not in seen_new_skills:
                seen_new_skills.add(key)
                changes.append(
                    ProfileSyncChange(
                        id=f"skill:{key}",
                        section="skills",
                        field=raw,
                        before=None,
                        after=raw,
                    )
                )
    return changes
