"""Pure claim reconciliation, superseding, conflict detection, and skill materialization."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from wecanfindintern.domain.skills import skill_key
from wecanfindintern.knowledge.models import (
    ClaimConflict,
    ClaimDraft,
    ClaimSourceType,
    KnowledgeClaim,
    KnowledgeSkill,
)

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def normalize_subject_key(kind: str, raw_key: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw_key or "").strip().lower())
    if kind == "skill":
        raw_skill = cleaned.removeprefix("skill:").strip()
        canonical = skill_key(raw_skill) or raw_skill
        return f"skill:{canonical}"
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        slug = re.sub(r"[^a-z0-9._-]+", "-", rest.strip()).strip("-")
        return f"{prefix}:{slug or 'general'}"
    slug = re.sub(r"[^a-z0-9._-]+", "-", cleaned).strip("-")
    return f"{kind}:{slug or 'general'}"


def _has_numeric_conflict(a: str, b: str) -> bool:
    nums_a = set(_NUMBER_RE.findall(a))
    nums_b = set(_NUMBER_RE.findall(b))
    if nums_a and nums_b and nums_a != nums_b:
        return True
    years_a = set(_YEAR_RE.findall(a))
    years_b = set(_YEAR_RE.findall(b))
    return bool(years_a and years_b and years_a != years_b)


@dataclass(slots=True)
class ReconcileResult:
    new_claims: list[KnowledgeClaim] = field(default_factory=list)
    superseded: list[tuple[str, str]] = field(default_factory=list)  # (old_id, new_id)
    conflicts: list[ClaimConflict] = field(default_factory=list)


def reconcile_claims(
    existing: list[KnowledgeClaim],
    drafts: list[ClaimDraft],
    *,
    source_type: ClaimSourceType,
    source_ref: str | None = None,
    force_pending: bool = False,
) -> ReconcileResult:
    """Merge incoming drafts against active claims, detecting numeric/date conflicts."""

    now = datetime.now(UTC)
    status = "pending" if (force_pending or source_type == "inference") else "active"

    active_by_key: dict[tuple[str, str], KnowledgeClaim] = {}
    for claim in existing:
        if claim.status == "active":
            active_by_key[(claim.kind, claim.subject_key)] = claim

    result = ReconcileResult()
    seen_incoming: set[tuple[str, str, str]] = set()

    for draft in drafts:
        norm_key = normalize_subject_key(draft.kind, draft.subject_key)
        stmt = draft.statement.strip()
        if not stmt:
            continue
        dedup = (draft.kind, norm_key, stmt.lower())
        if dedup in seen_incoming:
            continue
        seen_incoming.add(dedup)

        prev = active_by_key.get((draft.kind, norm_key))
        if prev is not None and prev.statement.strip().lower() == stmt.lower():
            continue

        claim_id = str(uuid4())
        incoming = KnowledgeClaim(
            id=claim_id,
            kind=draft.kind,
            subject_key=norm_key,
            statement=stmt,
            attributes=dict(draft.attributes),
            evidence=(draft.evidence or stmt)[:1000],
            source_type=source_type,
            source_ref=source_ref,
            confidence=draft.confidence,
            status=status,
            created_at=now,
            updated_at=now,
        )

        if prev is not None and status == "active":
            if source_type != "user_edit" and _has_numeric_conflict(prev.statement, stmt):
                result.conflicts.append(
                    ClaimConflict(
                        id=f"conflict:{norm_key}",
                        subject_key=norm_key,
                        existing_claim_id=prev.id,
                        existing_statement=prev.statement,
                        incoming_statement=stmt,
                        question=(
                            f"We have two different details for {norm_key}: "
                            f"'{prev.statement}' vs '{stmt}'. Which one is accurate?"
                        ),
                    )
                )
            result.superseded.append((prev.id, claim_id))
            active_by_key[(draft.kind, norm_key)] = incoming
        elif status == "active":
            active_by_key[(draft.kind, norm_key)] = incoming

        result.new_claims.append(incoming)

    return result


def materialize_skills(claims: list[KnowledgeClaim]) -> list[KnowledgeSkill]:
    """Build the skill graph from active skill claims."""

    grouped: dict[str, dict[str, Any]] = {}
    now = datetime.now(UTC)

    for claim in claims:
        if claim.status != "active" or claim.kind != "skill":
            continue
        raw_name = (
            str(claim.attributes.get("display") or claim.attributes.get("name") or "")
            or claim.subject_key.removeprefix("skill:")
        ).strip()
        key = skill_key(raw_name) or skill_key(claim.subject_key.removeprefix("skill:"))
        if not key:
            continue

        level_val = claim.attributes.get("level")
        try:
            level = max(0, min(4, int(level_val))) if level_val is not None else 1
        except (TypeError, ValueError):
            level = 1

        entry = grouped.get(key)
        if entry is None:
            grouped[key] = {
                "skill_key": key,
                "display": raw_name or key,
                "category": str(claim.attributes.get("category") or ""),
                "level": level,
                "evidence_count": 1,
                "last_used": claim.attributes.get("last_used"),
                "claim_ids": [claim.id],
            }
        else:
            entry["level"] = max(entry["level"], level)
            entry["evidence_count"] += 1
            if claim.id not in entry["claim_ids"]:
                entry["claim_ids"].append(claim.id)
            if not entry["category"] and claim.attributes.get("category"):
                entry["category"] = str(claim.attributes["category"])
            if claim.attributes.get("last_used"):
                entry["last_used"] = str(claim.attributes["last_used"])

    return [
        KnowledgeSkill(
            skill_key=item["skill_key"],
            display=item["display"],
            category=item["category"],
            level=item["level"],
            evidence_count=item["evidence_count"],
            last_used=str(item["last_used"]) if item["last_used"] else None,
            claim_ids=item["claim_ids"],
            updated_at=now,
        )
        for item in sorted(
            grouped.values(),
            key=lambda x: (-x["level"], -x["evidence_count"], x["skill_key"]),
        )
    ]
