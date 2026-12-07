"""GapPlan LangGraph workflow: target -> requirements -> gaps -> growth plan (§4.4)."""

from __future__ import annotations

import asyncio
import re
from datetime import date, timedelta
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import (
    emit_card,
    emit_progress,
    emit_step,
    emit_text,
    say,
)
from wecanfindintern.agent.runtime.interrupts import ask
from wecanfindintern.agent.runtime.llm import structured
from wecanfindintern.agent.workflows.recall import normalize_candidate, recall_jobs
from wecanfindintern.domain.roles import resolve_role_family, role_search_query
from wecanfindintern.domain.roles import role_family as title_family
from wecanfindintern.growth.domain.gaps import assess_gaps
from wecanfindintern.growth.domain.matrix import (
    build_requirement_matrix,
    fallback_requirements_from_job,
)
from wecanfindintern.growth.domain.planner import trim_plan_tasks, validate_plan_tasks
from wecanfindintern.growth.models import (
    ExtractedRequirements,
    GapExplanationsOutput,
    GapItem,
    GeneratedPlanOutput,
    PlanTaskDraft,
    RequirementItem,
)
from wecanfindintern.growth.prompts import (
    explain_gaps_system_prompt,
    explain_gaps_user_prompt,
    extract_requirements_system_prompt,
    extract_requirements_user_prompt,
    generate_plan_system_prompt,
    generate_plan_user_prompt,
)
from wecanfindintern.growth.public import GrowthFacade
from wecanfindintern.knowledge.domain.profile_skills import merge_profile_skills
from wecanfindintern.knowledge.public import KnowledgeFacade

ROLE_SAMPLE_SIZE = 20


async def sample_role_jobs(deps: Any, role_text: str) -> list[dict[str, Any]]:
    """Up to 20 postings for a role: text search first, then the family's title words."""

    family = resolve_role_family(role_text)
    jobs = await recall_jobs(deps, query=role_text, limit=30, with_description=True)
    if len(jobs) < ROLE_SAMPLE_SIZE and family != "other":
        seen = {(job["source"], job["job_id"]) for job in jobs}
        extra = await recall_jobs(
            deps, query=role_search_query([family]), limit=30, with_description=True
        )
        jobs += [job for job in extra if (job["source"], job["job_id"]) not in seen]
    if family != "other":
        in_family = [job for job in jobs if title_family(job.get("title")) == family]
        if len(in_family) >= 3:
            jobs = in_family
    return jobs[:ROLE_SAMPLE_SIZE]


class GapPlanState(TypedDict, total=False):
    language: str
    target_kind: str  # "job" | "job_set" | "role_family"
    job_refs: list[dict[str, Any]]
    role_family: str
    only_gap: bool
    jobs: list[dict[str, Any]]
    matrix: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    readiness: float
    report_id: str
    constraints: dict[str, Any]
    hours_per_week: float
    weeks: int
    start_date: str
    end_date: str
    focus: str
    plan_title: str
    draft_tasks: list[dict[str, Any]]
    validation_errors: list[str]
    plan_retries: int
    review_decision: dict[str, Any]
    result: dict[str, Any]


def _growth(runtime: Runtime[RunContext]) -> GrowthFacade:
    svc = runtime.context.deps.services.get("growth")
    if svc is None:
        raise ToolError("growth_unavailable", "Growth service is not configured.")
    return svc


def _knowledge(runtime: Runtime[RunContext]) -> KnowledgeFacade | None:
    return runtime.context.deps.services.get("knowledge")


async def resolve_target(state: GapPlanState, runtime: Runtime[RunContext]) -> GapPlanState:
    language = state.get("language", "en")
    emit_step("resolve_target", say(language, "解析目标岗位", "Resolving target roles"), "started")
    deps = runtime.context.deps
    job_refs = list(state.get("job_refs") or [])
    role_family = (state.get("role_family") or "").strip()
    jobs: list[dict[str, Any]] = []

    if job_refs:
        for ref in job_refs[:20]:
            jid = str(ref.get("job_id") or ref.get("id") or "")
            source = str(ref.get("source") or "public")
            if not jid:
                continue
            if source == "waterloo_work" and deps.waterlooworks is not None:
                item = await deps.waterlooworks.get_job(jid)
                if item:
                    jobs.append(normalize_candidate({**item, "job_id": jid}, "waterloo_work"))
                    continue
            elif source == "public":
                detail = None
                try:
                    detail = await deps.job_repo.get_job(UUID(jid))
                except ValueError:
                    detail = None
                if detail is not None:
                    jobs.append(normalize_candidate(detail.model_dump(mode="json"), "public"))
                    continue
            if ref.get("jd") or ref.get("title"):
                jobs.append(
                    {
                        "job_id": jid,
                        "source": source,
                        "title": ref.get("title") or "Target Role",
                        "company": ref.get("company") or "",
                        "description": ref.get("jd") or "",
                        "skill_tags": ref.get("skill_tags") or [],
                    }
                )
        target_kind = "job" if len(jobs) <= 1 else "job_set"
    else:
        target_kind = "role_family"
        role_family = role_family or "software engineer intern"
        jobs = await sample_role_jobs(deps, role_family)
        job_refs = [
            {"source": j["source"], "job_id": j["job_id"], "title": j.get("title", "")}
            for j in jobs
        ]

    emit_step("resolve_target", say(language, "解析目标岗位", "Resolving target roles"), "finished")
    return {
        "target_kind": target_kind,
        "role_family": role_family,
        "job_refs": job_refs,
        "jobs": jobs,
    }


async def extract_and_assess(state: GapPlanState, runtime: Runtime[RunContext]) -> GapPlanState:
    language = state.get("language", "en")
    jobs = state.get("jobs") or []
    if not jobs:
        emit_text(
            say(
                language,
                "没有找到可用于分析的岗位样本。换一个岗位名称，或先同步岗位数据后再试。",
                "No postings were found to analyse. Try another role name, or sync jobs first.",
            )
        )
        return {"only_gap": True, "result": {"status": "no_jobs"}}
    emit_step(
        "extract_requirements",
        say(language, "抽取岗位需求并评估差距", "Extracting requirements & assessing gaps"),
        "started",
    )

    async def _extract_one(idx: int, job: dict[str, Any]) -> list[RequirementItem]:
        emit_progress(
            say(language, "正在抽取岗位需求", "Extracting job requirements"),
            current=idx,
            total=max(len(jobs), 1),
        )
        jd = str(job.get("description") or job.get("jd") or "").strip()
        if jd and runtime.context.deps.llm is not None:
            try:
                out = await structured(
                    runtime.context.deps,
                    ExtractedRequirements,
                    system=extract_requirements_system_prompt(),
                    user=extract_requirements_user_prompt(
                        str(job.get("title") or ""),
                        str(job.get("company_name") or job.get("company") or ""),
                        jd,
                    ),
                    tier="fast",
                    use_cache=True,
                )
                if out.requirements:
                    return out.requirements
            except ToolError:
                pass
        return fallback_requirements_from_job(job)

    per_job = await asyncio.gather(*(_extract_one(i + 1, j) for i, j in enumerate(jobs)))
    matrix = build_requirement_matrix(list(per_job))

    knowledge = _knowledge(runtime)
    profile = await runtime.context.deps.profile_repo.get_profile()
    skill_graph = (
        await knowledge.effective_skills(profile)
        if knowledge is not None
        else merge_profile_skills([], profile)
    )
    wiki_version = await knowledge.repo.wiki_version() if knowledge is not None else 0
    gaps, readiness = assess_gaps(matrix, skill_graph)

    # Enrich top-5 gaps with grounded explanations from deep model (best-effort)
    top_gaps = [g for g in gaps if g.severity > 0][:5]
    if top_gaps and runtime.context.deps.llm is not None:
        summary = await knowledge.candidate_summary(max_tokens=500) if knowledge is not None else ""
        try:
            explained = await structured(
                runtime.context.deps,
                GapExplanationsOutput,
                system=explain_gaps_system_prompt(),
                user=explain_gaps_user_prompt(
                    [g.model_dump(mode="json") for g in top_gaps], summary, language
                ),
                tier="deep",
            )
            by_key = {e.skill_key: e for e in explained.explanations}
            gaps = [
                g.model_copy(
                    update={
                        "why_important": by_key[g.skill_key].why_important,
                        "transferable_claim_ids": by_key[g.skill_key].transferable_claim_ids,
                    }
                )
                if g.skill_key in by_key
                else g
                for g in gaps
            ]
        except ToolError:
            pass

    growth = _growth(runtime)
    target_meta: dict[str, Any] = (
        {"role_family": state.get("role_family", "")}
        if state.get("target_kind") == "role_family"
        else {"job_refs": state.get("job_refs") or []}
    )
    report = await growth.repo.save_gap_report(
        target_kind=state.get("target_kind") or "job",
        target=target_meta,
        job_refs=state.get("job_refs") or [],
        requirement_matrix=matrix,
        gaps=gaps,
        readiness=readiness,
        wiki_version=wiki_version,
    )

    emit_card(
        "gap_report",
        {
            "report_id": report.id,
            "readiness": report.readiness,
            "sample_size": len(jobs),
            "gaps": [g.model_dump(mode="json") for g in report.gaps[:10]],
        },
    )
    top = [g.display for g in gaps if g.severity > 0][:4]
    emit_text(
        say(
            language,
            f"基于 {len(jobs)} 个岗位样本，你的准备度约为 {readiness:.0f}%。"
            + (f"最需要补强：{'、'.join(top)}。" if top else "目前没有明显的技能缺口。"),
            f"Across {len(jobs)} sample posting(s), your readiness is about {readiness:.0f}%. "
            + (f"Biggest gaps: {', '.join(top)}." if top else "No clear skill gaps right now."),
        )
    )
    emit_step(
        "extract_requirements",
        say(language, "抽取岗位需求并评估差距", "Extracting requirements & assessing gaps"),
        "finished",
    )
    return {
        "matrix": [r.model_dump(mode="json") for r in matrix],
        "gaps": [g.model_dump(mode="json") for g in gaps],
        "readiness": readiness,
        "report_id": report.id,
        "result": {"report_id": report.id, "readiness": readiness},
    }


def _after_assess(state: GapPlanState) -> str:
    return END if state.get("only_gap") else "plan_constraints"


def plan_constraints(state: GapPlanState) -> GapPlanState:
    """Interrupt node: ask weekly hours, timeframe, and priority focus (all optional)."""

    language = state.get("language", "en")
    answers = ask(
        "questions",
        {
            "questions": [
                {
                    "id": "hours_per_week",
                    "text": say(
                        language,
                        "每周可以投入多少小时？（默认 6 小时）",
                        "How many hours per week can you invest? (default: 6)",
                    ),
                    "optional": True,
                },
                {
                    "id": "weeks",
                    "text": say(
                        language,
                        "计划周期几周？（默认 4 周）",
                        "How many weeks should the plan cover? (default: 4)",
                    ),
                    "optional": True,
                },
                {
                    "id": "focus",
                    "text": say(
                        language,
                        "有没有优先想补强的方向？（可留空）",
                        "Any specific gaps you want to prioritize? (optional)",
                    ),
                    "optional": True,
                },
            ]
        },
    )
    return {"constraints": answers}


_ZH_DIGITS = {
    "一": 1,
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _parse_float(raw: Any, default: float, lo: float, hi: float) -> float:
    """First number in free text: '10', '10h', '8 hours', '十二小时', '两周'."""

    text = str(raw or "").strip()
    match = re.search(r"\d+(?:\.\d+)?", text)
    if match:
        return max(lo, min(hi, float(match.group())))
    zh = re.search(r"([一两二三四五六七八九]?)(十?)([一二三四五六七八九]?)", text)
    if zh and any(zh.groups()):
        tens, ten, ones = zh.groups()
        value = (_ZH_DIGITS.get(tens, 1) * 10 if ten else _ZH_DIGITS.get(tens, 0)) + (
            _ZH_DIGITS.get(ones, 0)
        )
        if value:
            return max(lo, min(hi, float(value)))
    return default


async def generate_plan(state: GapPlanState, runtime: Runtime[RunContext]) -> GapPlanState:
    language = state.get("language", "en")
    emit_step("generate_plan", say(language, "生成成长计划", "Generating growth plan"), "started")
    answers = (state.get("constraints") or {}).get("answers") or {}
    hours = state.get("hours_per_week") or _parse_float(
        answers.get("hours_per_week"), 6.0, 1.0, 40.0
    )
    weeks = int(state.get("weeks") or _parse_float(answers.get("weeks"), 4.0, 1.0, 16.0))
    focus = str(state.get("focus") or answers.get("focus") or "").strip()
    start = state.get("start_date") or date.today().isoformat()
    end = state.get("end_date") or (date.fromisoformat(start) + timedelta(weeks=weeks)).isoformat()
    title_hint = state.get("role_family") or (
        (state.get("jobs") or [{}])[0].get("title") or "Target Role"
    )

    out = await structured(
        runtime.context.deps,
        GeneratedPlanOutput,
        system=generate_plan_system_prompt(),
        user=generate_plan_user_prompt(
            title_hint=str(title_hint),
            gaps=state.get("gaps") or [],
            hours_per_week=hours,
            weeks=weeks,
            start_date=start,
            end_date=end,
            focus=focus,
            language=language,
            validation_errors=state.get("validation_errors") or None,
        ),
        tier="deep",
    )

    gaps = [GapItem.model_validate(g) for g in state.get("gaps") or []]
    errors = validate_plan_tasks(
        out.tasks, gaps, hours_per_week=hours, start_date=start, end_date=end
    )
    retries = int(state.get("plan_retries") or 0)
    tasks = out.tasks
    if errors and retries >= 1:
        tasks = trim_plan_tasks(tasks, hours_per_week=hours, start_date=start, end_date=end)
        errors = []

    emit_step("generate_plan", say(language, "生成成长计划", "Generating growth plan"), "finished")
    return {
        "hours_per_week": hours,
        "weeks": weeks,
        "start_date": start,
        "end_date": end,
        "focus": focus,
        "plan_title": out.title,
        "draft_tasks": [t.model_dump(mode="json") for t in tasks],
        "validation_errors": errors,
        "plan_retries": retries + 1,
    }


def _after_generate(state: GapPlanState) -> str:
    if (state.get("validation_errors") or []) and int(state.get("plan_retries") or 0) < 2:
        return "generate_plan"
    return "review_plan"


def review_plan(state: GapPlanState) -> GapPlanState:
    """Interrupt node: user approves drafted weeks."""

    language = state.get("language", "en")
    tasks = state.get("draft_tasks") or []
    by_week: dict[int, list[dict[str, Any]]] = {}
    for t in tasks:
        by_week.setdefault(int(t["week_index"]), []).append(t)
    items = [
        {
            "id": f"week:{w}",
            "label": f"Week {w} ({sum(float(x['est_hours']) for x in wtasks):.1f}h)",
            "after": "; ".join(x["title"] for x in wtasks),
        }
        for w, wtasks in sorted(by_week.items())
    ]
    decision = ask(
        "approval",
        {
            "title": say(language, "确认保存成长计划", "Confirm growth plan"),
            "items": items,
            "partial": True,
        },
    )
    return {"review_decision": decision}


async def commit_plan(state: GapPlanState, runtime: Runtime[RunContext]) -> GapPlanState:
    language = state.get("language", "en")
    decision = state.get("review_decision") or {}
    drafts = [PlanTaskDraft.model_validate(t) for t in state.get("draft_tasks") or []]
    all_weeks = {f"week:{t.week_index}" for t in drafts}
    approved_weeks = (
        all_weeks
        if decision.get("approve_all")
        else {w for w in (decision.get("approved") or []) if w in all_weeks}
    )
    if not approved_weeks:
        emit_text(
            say(language, "已保留差距报告，未创建计划。", "Gap report saved; plan discarded.")
        )
        return {"result": {"report_id": state.get("report_id"), "plan_id": None}}

    kept = [t for t in drafts if f"week:{t.week_index}" in approved_weeks]
    growth = _growth(runtime)
    plan = await growth.repo.save_plan(
        gap_report_id=state.get("report_id"),
        title=state.get("plan_title") or "Growth Plan",
        hours_per_week=float(state.get("hours_per_week") or 6.0),
        start_date=state.get("start_date") or date.today().isoformat(),
        end_date=state.get("end_date") or (date.today() + timedelta(weeks=4)).isoformat(),
        tasks=kept,
    )
    emit_card(
        "plan",
        {
            "plan_id": plan.id,
            "title": plan.title,
            "hours_per_week": plan.hours_per_week,
            "task_count": len(plan.tasks),
        },
    )
    emit_text(
        say(
            language,
            f"已创建成长计划「{plan.title}」，共 {len(plan.tasks)} 个任务。",
            f"Created growth plan '{plan.title}' with {len(plan.tasks)} task(s).",
        )
    )
    return {
        "result": {
            "report_id": state.get("report_id"),
            "plan_id": plan.id,
            "readiness": state.get("readiness"),
        }
    }


def build() -> StateGraph:
    graph = StateGraph(GapPlanState, context_schema=RunContext)
    graph.add_node("resolve_target", resolve_target)
    graph.add_node("extract_and_assess", extract_and_assess)
    graph.add_node("plan_constraints", plan_constraints)
    graph.add_node("generate_plan", generate_plan)
    graph.add_node("review_plan", review_plan)
    graph.add_node("commit_plan", commit_plan)

    graph.add_edge(START, "resolve_target")
    graph.add_edge("resolve_target", "extract_and_assess")
    graph.add_conditional_edges("extract_and_assess", _after_assess, ["plan_constraints", END])
    graph.add_edge("plan_constraints", "generate_plan")
    graph.add_conditional_edges("generate_plan", _after_generate, ["generate_plan", "review_plan"])
    graph.add_edge("review_plan", "commit_plan")
    graph.add_edge("commit_plan", END)
    return graph
