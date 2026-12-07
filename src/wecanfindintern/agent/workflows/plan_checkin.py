"""PlanCheckin LangGraph workflow: weekly progress review and remaining-week replan (§4.5)."""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import emit_card, emit_step, emit_text, say
from wecanfindintern.agent.runtime.interrupts import ask
from wecanfindintern.agent.runtime.llm import structured
from wecanfindintern.growth.domain.planner import trim_plan_tasks
from wecanfindintern.growth.models import GeneratedPlanOutput, PlanTaskDraft
from wecanfindintern.growth.prompts import replan_system_prompt, replan_user_prompt
from wecanfindintern.growth.public import GrowthFacade
from wecanfindintern.knowledge.models import ClaimDraft
from wecanfindintern.knowledge.public import KnowledgeFacade


def current_week(start_date: str, today: date | None = None) -> int:
    """1-based plan week that contains ``today``."""

    try:
        start = date.fromisoformat(str(start_date)[:10])
    except ValueError:
        return 1
    return max(1, ((today or date.today()) - start).days // 7 + 1)


class PlanCheckinState(TypedDict, total=False):
    language: str
    plan_id: str
    checkin_id: str
    week_index: int
    progress_summary: str
    remaining_weeks: list[int]
    reflection: dict[str, Any]
    new_tasks: list[dict[str, Any]]
    review_decision: dict[str, Any]
    result: dict[str, Any]


def _growth(runtime: Runtime[RunContext]) -> GrowthFacade:
    svc = runtime.context.deps.services.get("growth")
    if svc is None:
        raise ToolError("growth_unavailable", "Growth service is not configured.")
    return svc


async def summarize_progress(
    state: PlanCheckinState, runtime: Runtime[RunContext]
) -> PlanCheckinState:
    language = state.get("language", "en")
    emit_step(
        "summarize_progress", say(language, "汇总本周进度", "Summarizing progress"), "started"
    )
    growth = _growth(runtime)
    plan_id = state.get("plan_id")
    if not plan_id:
        active = await growth.list_plans(status="active")
        if not active:
            raise ToolError("no_active_plan", "No active growth plan found.")
        plan_id = active[0].id
    plan = await growth.get_plan(plan_id)
    if plan is None:
        raise ToolError("plan_not_found", f"Growth plan not found: {plan_id}")

    done = [t for t in plan.tasks if t.status == "done"]
    skipped = [t for t in plan.tasks if t.status == "skipped"]
    todo = [t for t in plan.tasks if t.status in {"todo", "doing"}]
    week_index = int(state.get("week_index") or 0) or current_week(plan.start_date)
    remaining_weeks = sorted({t.week_index for t in todo if t.week_index >= week_index}) or [
        week_index + 1
    ]
    rate = round(100.0 * len(done) / max(len(plan.tasks), 1), 1)
    summary = say(
        language,
        f"计划「{plan.title}」第 {week_index} 周：已完成 {len(done)}/{len(plan.tasks)} 项"
        f"（{rate}%），跳过 {len(skipped)} 项，剩余 {len(todo)} 项。",
        f"Plan '{plan.title}', week {week_index}: {len(done)}/{len(plan.tasks)} tasks "
        f"completed ({rate}%), {len(skipped)} skipped, {len(todo)} remaining.",
    )
    emit_text(summary)
    emit_step(
        "summarize_progress", say(language, "汇总本周进度", "Summarizing progress"), "finished"
    )
    return {
        "plan_id": plan.id,
        "week_index": week_index,
        "progress_summary": summary,
        "remaining_weeks": remaining_weeks,
    }


def ask_reflection(state: PlanCheckinState) -> PlanCheckinState:
    """Interrupt node: ask blockers and newly learned skills."""

    language = state.get("language", "en")
    answers = ask(
        "questions",
        {
            "questions": [
                {
                    "id": "blockers",
                    "text": say(
                        language,
                        "本周有哪些卡壳或耗时超出预期的任务？",
                        "What felt slow, blocked, or harder than expected this week?",
                    ),
                    "optional": True,
                },
                {
                    "id": "learned",
                    "text": say(
                        language,
                        "本周新掌握了哪些技能或产出了什么成果？",
                        "What new skills or concrete deliverables did you finish?",
                    ),
                    "optional": True,
                },
            ]
        },
    )
    return {"reflection": answers}


async def ingest_and_replan(
    state: PlanCheckinState, runtime: Runtime[RunContext]
) -> PlanCheckinState:
    language = state.get("language", "en")
    answers = (state.get("reflection") or {}).get("answers") or {}
    learned = str(answers.get("learned") or "").strip()
    blockers = str(answers.get("blockers") or "").strip()

    knowledge: KnowledgeFacade | None = runtime.context.deps.services.get("knowledge")
    if learned and knowledge is not None:
        await knowledge.add_claims(
            [
                ClaimDraft(
                    kind="achievement",
                    subject_key=f"checkin:{state.get('plan_id')}:w{state.get('week_index', 1)}",
                    statement=learned[:500],
                    evidence=learned[:500],
                    confidence=0.9,
                )
            ],
            source_type="plan_task",
            source_ref=state.get("plan_id"),
            force_pending=True,
        )

    growth = _growth(runtime)
    plan = await growth.get_plan(str(state.get("plan_id")))
    if plan is None:
        return {"new_tasks": []}

    emit_step("replan", say(language, "调整剩余周计划", "Replanning remaining weeks"), "started")
    out = await structured(
        runtime.context.deps,
        GeneratedPlanOutput,
        system=replan_system_prompt(),
        user=replan_user_prompt(
            plan_title=plan.title,
            completed_summary=state.get("progress_summary") or "",
            reflection=f"Blockers: {blockers or 'none'}\nLearned: {learned or 'none'}",
            remaining_weeks=state.get("remaining_weeks") or [2],
            hours_per_week=plan.hours_per_week,
            start_date=plan.start_date,
            end_date=plan.end_date,
            language=language,
        ),
        tier="deep",
    )
    trimmed = trim_plan_tasks(
        out.tasks,
        hours_per_week=plan.hours_per_week,
        start_date=plan.start_date,
        end_date=plan.end_date,
    )
    emit_step("replan", say(language, "调整剩余周计划", "Replanning remaining weeks"), "finished")
    return {"new_tasks": [t.model_dump(mode="json") for t in trimmed]}


def review_replan(state: PlanCheckinState) -> PlanCheckinState:
    """Interrupt node: approve adjusted remaining tasks."""

    language = state.get("language", "en")
    tasks = state.get("new_tasks") or []
    decision = ask(
        "approval",
        {
            "title": say(language, "确认调整剩余周任务", "Confirm remaining-week adjustments"),
            "items": [
                {
                    "id": f"task:{i}",
                    "label": f"Week {t['week_index']}: {t['title']} ({t['est_hours']}h)",
                    "after": t.get("deliverable") or t.get("detail", ""),
                }
                for i, t in enumerate(tasks)
            ],
            "partial": False,
        },
    )
    return {"review_decision": decision}


async def commit_checkin(state: PlanCheckinState, runtime: Runtime[RunContext]) -> PlanCheckinState:
    language = state.get("language", "en")
    growth = _growth(runtime)
    plan_id = str(state.get("plan_id"))
    decision = state.get("review_decision") or {}
    approved = bool(decision.get("approve_all") or decision.get("approved"))

    new_tasks = [PlanTaskDraft.model_validate(t) for t in state.get("new_tasks") or []]
    from_week = min(state.get("remaining_weeks") or [int(state.get("week_index") or 1)])
    updated_count = 0
    if approved and new_tasks:
        await growth.repo.replace_remaining_tasks(plan_id, from_week=from_week, new_tasks=new_tasks)
        updated_count = len(new_tasks)

    checkin_id = state.get("checkin_id")
    if checkin_id:
        await growth.repo.complete_checkin(
            checkin_id,
            summary=state.get("progress_summary") or "",
            adjustments={"applied": approved, "tasks_replaced": updated_count},
        )
    else:
        await growth.repo.create_checkin(
            plan_id=plan_id,
            week_index=int(state.get("week_index") or 1),
            status="done",
            summary=state.get("progress_summary") or "",
            adjustments={"applied": approved, "tasks_replaced": updated_count},
        )

    emit_card(
        "plan",
        {"plan_id": plan_id, "updated_tasks": updated_count, "checkin": True},
    )
    emit_text(
        say(
            language,
            f"每周复盘已完成，更新了 {updated_count} 项后续任务。",
            f"Weekly check-in saved ({updated_count} upcoming task(s) updated).",
        )
    )
    return {"result": {"plan_id": plan_id, "updated_tasks": updated_count}}


def build() -> StateGraph:
    graph = StateGraph(PlanCheckinState, context_schema=RunContext)
    graph.add_node("summarize_progress", summarize_progress)
    graph.add_node("ask_reflection", ask_reflection)
    graph.add_node("ingest_and_replan", ingest_and_replan)
    graph.add_node("review_replan", review_replan)
    graph.add_node("commit_checkin", commit_checkin)

    graph.add_edge(START, "summarize_progress")
    graph.add_edge("summarize_progress", "ask_reflection")
    graph.add_edge("ask_reflection", "ingest_and_replan")
    graph.add_edge("ingest_and_replan", "review_replan")
    graph.add_edge("review_replan", "commit_checkin")
    graph.add_edge("commit_checkin", END)
    return graph
