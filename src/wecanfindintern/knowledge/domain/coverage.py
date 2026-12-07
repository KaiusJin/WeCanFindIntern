"""Deterministic coverage check against Knowledge Wiki page templates (§3.3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from wecanfindintern.knowledge.models import ClaimConflict, CoverageGap, KnowledgeClaim

SKIP_COOLDOWN_DAYS = 30

# Chinese copy for the fixed questions; English is written inline below.
_ZH: dict[str, tuple[str, str]] = {
    "overview:identity": (
        "用一句话介绍你的背景和目前所处阶段？",
        "用于岗位匹配和求职信的开头概述。",
    ),
    "goals:target": (
        "你的目标岗位、地点和实习学期是什么？",
        "用于范围内推荐和差距分析。",
    ),
    "skills:core": (
        "你最核心的技术技能有哪些？各自熟练到什么程度？",
        "用于构建技能图谱、匹配度和准备度评分。",
    ),
    "experience:metrics": (
        "「{statement}」带来了什么可量化的影响、规模或主要技术成果？",
        "具体数据能让差距分析和简历要点更有说服力。",
    ),
    "work_style:preferences": (
        "你对工作方式有什么偏好或限制吗（签证、远程/到岗、通勤）？",
        "用于过滤不符合你条件的岗位。",
    ),
    "conflict": (
        "关于 {subject} 有两条不同的信息：「{old}」和「{new}」，哪一条是准确的？",
        "解决冲突的事实能让你的 Wiki 保持准确。",
    ),
}


def _localize(gap: CoverageGap, language: str, **values: str) -> CoverageGap:
    if language != "zh":
        return gap
    key = "experience:metrics" if gap.field == "metrics" else gap.id
    if gap.field == "conflict":
        key = "conflict"
    copy = _ZH.get(key)
    if copy is None:
        return gap
    return gap.model_copy(update={"question": copy[0].format(**values), "why": copy[1]})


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
    language: str = "en",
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
    statements = {claim.subject_key: claim.statement[:80] for claim in active}
    by_conflict = {conflict.id: conflict for conflict in conflicts or []}
    localized = []
    for gap in gaps[:max_questions]:
        conflict = by_conflict.get(gap.id)
        localized.append(
            _localize(
                gap,
                language,
                statement=statements.get(gap.subject_key, ""),
                subject=gap.subject_key,
                old=conflict.existing_statement if conflict else "",
                new=conflict.incoming_statement if conflict else "",
            )
        )
    return localized
