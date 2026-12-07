"""Pure gap assessment and readiness scoring (§4.3)."""

from __future__ import annotations

import re

from wecanfindintern.growth.models import GapItem, MatrixRow
from wecanfindintern.knowledge.models import KnowledgeSkill

_NON_SKILL_KINDS = frozenset({"education", "experience_years", "authorization"})
_ALTERNATIVES = re.compile(r"\bor\b|\bsimilar\b|\bany of\b|/|或|任一|之一")


def _mentions(text: str, skill_key: str) -> bool:
    key = skill_key.strip().lower()
    if not key:
        return False
    return re.search(rf"(?<![\w+#]){re.escape(key)}(?![\w+#])", text) is not None


def _alternative_match(row: MatrixRow, skills: list[KnowledgeSkill]) -> KnowledgeSkill | None:
    """For "Java, C++, Python, or similar", the strongest known skill the row names."""

    text = f"{row.display} {row.skill_key}".lower()
    if not _ALTERNATIVES.search(text):
        return None
    named = [s for s in skills if _mentions(text, s.skill_key)]
    return max(named, key=lambda s: (s.level, s.evidence_count), default=None)


def assess_gaps(
    matrix: list[MatrixRow],
    skill_graph: list[KnowledgeSkill],
) -> tuple[list[GapItem], float]:
    """Compute per-requirement gaps, severity, blockers, and overall readiness (0..100)."""

    skills_by_key = {s.skill_key: s for s in skill_graph}
    gaps: list[GapItem] = []
    earned = 0.0
    total = 0.0

    for row in matrix:
        if row.kind in _NON_SKILL_KINDS:
            gaps.append(
                GapItem(
                    skill_key=row.skill_key,
                    display=row.display,
                    kind=row.kind,
                    current_level=0,
                    target_level=1,
                    gap=0,
                    weight=row.weight,
                    severity=0.0,
                    blocker_status="unknown",
                )
            )
            continue

        known = skills_by_key.get(row.skill_key) or _alternative_match(row, skill_graph)
        if known is None:
            current = 0
        else:
            # Cap at 1 when there is no supporting claim evidence (§4.3)
            current = min(known.level, 1) if known.evidence_count <= 0 else known.level

        if row.level_hint is not None:
            target = max(1, min(4, row.level_hint))
        else:
            target = 2 if row.must_ratio >= 0.5 else 1

        gap = max(0, target - current)
        severity = round(gap * row.weight, 4)
        earned += min(current, target) * row.weight
        total += target * row.weight

        gaps.append(
            GapItem(
                skill_key=row.skill_key,
                display=row.display,
                kind=row.kind,
                current_level=current,
                target_level=target,
                gap=gap,
                weight=row.weight,
                severity=severity,
            )
        )

    readiness = round(100.0 * earned / total, 1) if total > 0 else 0.0
    gaps.sort(key=lambda g: (-g.severity, -g.weight, g.skill_key))
    return gaps, readiness
