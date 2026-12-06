"""Deterministic coverage check against Knowledge Wiki page templates (§3.3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from wecanfindintern.knowledge.models import ClaimConflict, CoverageGap, KnowledgeClaim

SKIP_COOLDOWN_DAYS = 30


def _is_skipped(gap_id: str, skipped: dict[str, str], now: datetime) -> bool:
    raw = skipped.get(gap_id)
    if not raw:
        return False
    try:
        ts = datetime.fromisoformat(raw)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return (now - ts) < timedelta(days=SKIP_COOLDOWN_DAYS)
    except ValueError:
        return False


def assess_coverage(
    claims: list[KnowledgeClaim],
    *,
    conflicts: list[ClaimConflict] | None = None,
    skipped_gaps: dict[str, str] | None = None,
    max_questions: int = 5,
) -> list[CoverageGap]:
    """Identify missing required Wiki fields and unresolved conflicts, ranked by importance."""

    now = datetime.now(UTC)
    skipped = skipped_gaps or {}
    active = [c for c in claims if c.status == "active"]
    by_kind: dict[str, list[KnowledgeClaim]] = {}
    for claim in active:
        by_kind.setdefault(claim.kind, []).append(claim)

    gaps: list[CoverageGap] = []

    # 1. Conflicts always rank highest (importance = 10)
    for conflict in conflicts or []:
        if not _is_skipped(conflict.id, skipped, now):
            gaps.append(
                CoverageGap(
                    id=conflict.id,
                    page="overview",
                    field="conflict",
                    subject_key=conflict.subject_key,
                    importance=10,
                    question=conflict.question,
                    why="Resolving conflicting facts keeps your Wiki accurate.",
                )
            )

    # 2. Overview: identity + education stage
    if not by_kind.get("identity"):
        gap_id = "overview:identity"
        if not _is_skipped(gap_id, skipped, now):
            gaps.append(
                CoverageGap(
                    id=gap_id,
                    page="overview",
                    field="identity",
                    subject_key="identity:summary",
                    importance=9,
                    question=(
                        "How would you describe your background and current stage in one sentence?"
                    ),
                    why="Used as the headline summary for job matching and cover letters.",
                )
            )

    # 3. Goals: target roles, locations, timeline
    if not by_kind.get("goal"):
        gap_id = "goals:target"
        if not _is_skipped(gap_id, skipped, now):
            gaps.append(
                CoverageGap(
                    id=gap_id,
                    page="goals",
                    field="target_roles",
                    subject_key="goal:target",
                    importance=8,
                    question=(
                        "What target roles, locations, and internship term are you aiming for?"
                    ),
                    why="Guides scoped job recommendations and gap analysis.",
                )
            )

    # 4. Skills: at least 3 skills with evidence
    if len(by_kind.get("skill", [])) < 3:
        gap_id = "skills:core"
        if not _is_skipped(gap_id, skipped, now):
            gaps.append(
                CoverageGap(
                    id=gap_id,
                    page="skills",
                    field="core_skills",
                    subject_key="skill:core",
                    importance=8,
                    question=(
                        "What are your top technical skills and how proficient are you in each?"
                    ),
                    why="Builds your skill graph for matching and readiness scores.",
                )
            )

    # 5. Experience / project metrics
    for exp in by_kind.get("experience", [])[:3]:
        attrs = exp.attributes or {}
        if not attrs.get("metrics") and not attrs.get("scale"):
            gap_id = f"experience:{exp.subject_key}:metrics"
            if not _is_skipped(gap_id, skipped, now):
                gaps.append(
                    CoverageGap(
                        id=gap_id,
                        page=f"experience/{exp.subject_key.removeprefix('experience:')}",
                        field="metrics",
                        subject_key=exp.subject_key,
                        importance=6,
                        question=(
                            f"For '{exp.statement[:80]}', what was the measurable impact, scale, "
                            "or main technical outcome?"
                        ),
                        why="Concrete metrics strengthen gap analysis and resume bullet points.",
                    )
                )

    # 6. Work style & constraints
    if not by_kind.get("work_style") and not by_kind.get("constraint"):
        gap_id = "work_style:preferences"
        if not _is_skipped(gap_id, skipped, now):
            gaps.append(
                CoverageGap(
                    id=gap_id,
                    page="work_style",
                    field="work_style",
                    subject_key="work_style:general",
                    importance=4,
                    question=(
                        "Do you have any work-mode preferences or constraints "
                        "(visa, remote/onsite, commute)?"
                    ),
                    why="Helps filter out roles that don't fit your constraints.",
                )
            )

    gaps.sort(key=lambda g: (-g.importance, g.id))
    return gaps[:max_questions]
