"""Turn handlers: one user message, resume or workflow start, end to end."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.conversation.actions import ActionInput, ActionOutcome, run_action
from wecanfindintern.agent.conversation.answers import resume_value_from_text
from wecanfindintern.agent.conversation.known_jobs import collect_known_jobs, render_known_jobs
from wecanfindintern.agent.conversation.reply import render_attached, stream_reply
from wecanfindintern.agent.conversation.router import (
    PlanStep,
    TurnPlan,
    fast_route,
    route_named_jobs,
    router_system_prompt,
    router_user_prompt,
)
from wecanfindintern.agent.memory.config import settings as memory_settings
from wecanfindintern.agent.memory.manager import render_context_sections
from wecanfindintern.agent.memory.tokens import estimate_tokens
from wecanfindintern.agent.models import AgentWorkflow
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.driver import WorkflowDriver, WorkflowOutcome
from wecanfindintern.agent.runtime.events import TurnSink, language_of, say, text_event
from wecanfindintern.agent.runtime.llm import structured

logger = logging.getLogger(__name__)

MAX_ROUNDS = 3
WORKFLOW_ACTIONS = frozenset(
    {
        "remove_from_tracker",
        "update_profile",
        "update_wiki",
        "analyze_gap",
        "plan_checkin",
        "scoped_recommend",
    }
)


async def _memory_text(ctx: RunContext) -> str:
    memory = ctx.deps.memory
    if memory is None:
        return ""
    working = await memory.build_context(ctx.session_id)
    return "\n\n".join(render_context_sections(working))


def _waiting_text(workflow: AgentWorkflow | None) -> str:
    if workflow is None or not workflow.waiting:
        return "(none)"
    return (
        f"{workflow.name} ({workflow.title}) asks [{workflow.waiting.get('kind')}]: "
        + json.dumps(workflow.waiting.get("payload"), ensure_ascii=False)[:1500]
    )


async def _plan(
    ctx: RunContext,
    *,
    message: str,
    memory_text: str,
    known_text: str,
    attached_text: str,
    waiting: AgentWorkflow | None,
    done: list[str],
) -> TurnPlan:
    plan = await structured(
        ctx.deps,
        TurnPlan,
        system=router_system_prompt(),
        user=router_user_prompt(
            message=message,
            memory_text=memory_text,
            known_jobs_text=known_text,
            attached_text=attached_text,
            waiting_text=_waiting_text(waiting),
            done_text="\n".join(f"- {item}" for item in done) or "(none)",
        ),
        tier="fast",
    )
    logger.info(
        "Turn plan: %s",
        plan.model_dump_json(include={"workflow_action", "steps", "needs_more"})[:1500],
    )
    return plan


async def _run_steps(
    inp: ActionInput, steps: list[PlanStep]
) -> list[tuple[PlanStep, ActionOutcome | ToolError]]:
    async def one(step: PlanStep) -> ActionOutcome | ToolError:
        try:
            return await run_action(inp, step.action, step.arguments)
        except ToolError as error:
            if error.error_type == "llm_config_missing":
                raise
            logger.info("Action %s failed: %s", step.action, error)
            return error

    if any(step.action in WORKFLOW_ACTIONS for step in steps):
        results = []
        for step in steps:
            results.append(await one(step))
            if isinstance(results[-1], ActionOutcome) and results[-1].stops_turn:
                break
        return list(zip(steps, results, strict=False))
    results = await asyncio.gather(*(one(step) for step in steps))
    return list(zip(steps, results, strict=True))


async def _finish(ctx: RunContext, sink: Any) -> None:
    text = sink.text
    if text or sink.cards:
        await ctx.repo.add_message(
            ctx.session_id,
            "assistant",
            text,
            token_count=estimate_tokens(text),
            turn_id=sink.turn_id,
            cards=sink.cards,
        )
    await ctx.repo.touch_session(ctx.session_id)
    memory = ctx.deps.memory
    if memory is not None and ctx.deps.llm is not None:
        try:
            if await memory.record_turn(ctx.session_id):
                if memory_settings.maintenance_inline:
                    await memory.run_maintenance(ctx.session_id, ctx.deps)
                else:
                    memory.schedule_maintenance(ctx.session_id, ctx.deps)
        except Exception:  # pragma: no cover - memory is best effort
            logger.exception("Memory maintenance failed")
    await sink.emit({"type": "done"})


async def _say(sink: TurnSink, text: str) -> None:
    if text:
        await sink.emit(text_event(text))


def _workflow_note(outcome: WorkflowOutcome, language: str) -> str:
    if outcome.status == "waiting" and (outcome.interrupt or {}).get("kind") == "approval":
        return say(
            language,
            "我已准备好这项更改，请检查后确认或取消。",
            "The change is ready. Review it, then confirm or cancel.",
        )
    return ""


async def handle_message(
    ctx: RunContext,
    sink: Any,
    driver: WorkflowDriver,
    *,
    content: str,
    attached: list[dict[str, Any]],
) -> None:
    language = language_of(content)
    ctx.language = sink.language = language
    await ctx.repo.add_message(
        ctx.session_id,
        "user",
        content,
        token_count=estimate_tokens(content),
        turn_id=sink.turn_id,
    )
    waiting = await ctx.repo.waiting_workflow(ctx.session_id)
    plan = fast_route(content, attached, waiting.waiting if waiting else None)

    memory_text = known_text = ""
    attached_text = render_attached(attached)
    if plan is None or plan.needs_more:
        memory_text = await _memory_text(ctx)
        history = await ctx.repo.list_messages(ctx.session_id, limit=40)
        known = collect_known_jobs(attached, history)
        known_text = render_known_jobs(known)
        named = None if waiting else route_named_jobs(content, known)
        plan = named or await _plan(
            ctx,
            message=content,
            memory_text=memory_text,
            known_text=known_text,
            attached_text=attached_text,
            waiting=waiting,
            done=[],
        )

    if waiting is not None and plan.workflow_action == "cancel":
        await driver.cancel(ctx, waiting, sink)
        await _say(sink, say(language, "好的，已取消。", "OK, cancelled."))
        await _finish(ctx, sink)
        return
    if waiting is not None and plan.workflow_action == "answer" and waiting.waiting:
        value = await resume_value_from_text(ctx.deps, waiting.waiting, content)
        outcome = await driver.resume(
            ctx, waiting, str(waiting.waiting.get("interrupt_id")), value, sink
        )
        await _say(sink, _workflow_note(outcome, language))
        await _finish(ctx, sink)
        return

    inp = ActionInput(ctx=ctx, sink=sink, driver=driver, user_message=content)
    done: list[str] = []
    outcomes: list[ActionOutcome] = []
    failures: list[str] = []
    rounds = 0
    while plan.steps and rounds < MAX_ROUNDS:
        rounds += 1
        for step, result in await _run_steps(inp, plan.steps[:4]):
            if isinstance(result, ToolError):
                failures.append(f"{step.action} failed: {result}")
                done.append(f"{step.action} failed: {str(result)[:300]}")
                continue
            outcomes.append(result)
            done.append(result.summary)
        workflow = next((item.workflow for item in outcomes if item.workflow), None)
        if workflow is not None:
            await _say(sink, _workflow_note(workflow, language))
            await _finish(ctx, sink)
            return
        if not plan.needs_more:
            break
        if not memory_text:
            memory_text = await _memory_text(ctx)
            history = await ctx.repo.list_messages(ctx.session_id, limit=40)
            known_text = render_known_jobs(collect_known_jobs(attached, history))
        plan = await _plan(
            ctx,
            message=content,
            memory_text=memory_text,
            known_text=known_text,
            attached_text=attached_text,
            waiting=waiting,
            done=done,
        )

    direct = [item.direct_reply for item in outcomes if item.direct_reply]
    if outcomes and len(direct) == len(outcomes) and not failures:
        await _say(sink, "\n\n".join(direct))
    elif outcomes or failures:
        fallback = "\n\n".join(direct) or say(
            language,
            "我完成了能执行的步骤，但暂时无法整理最终回复。",
            "I completed the steps I could, but couldn't prepare the final answer.",
        )
        await stream_reply(
            ctx.deps,
            sink,
            message=content,
            memory_text=memory_text,
            attached_text=attached_text,
            summaries=done,
            fallback=fallback,
        )
    else:
        await _say(
            sink,
            plan.reply
            or say(
                language,
                "可以再具体说说你想做什么吗？",
                "Could you say a bit more about what you need?",
            ),
        )
    await _finish(ctx, sink)


async def handle_resume(
    ctx: RunContext,
    sink: Any,
    driver: WorkflowDriver,
    *,
    workflow: AgentWorkflow,
    interrupt_id: str,
    value: dict[str, Any],
    language: str,
) -> None:
    ctx.language = sink.language = language
    outcome = await driver.resume(ctx, workflow, interrupt_id, value, sink)
    await _say(sink, _workflow_note(outcome, language))
    await _finish(ctx, sink)


async def handle_start(
    ctx: RunContext,
    sink: Any,
    driver: WorkflowDriver,
    *,
    name: str,
    inputs: dict[str, Any],
    language: str,
) -> None:
    ctx.language = sink.language = language
    outcome = await driver.start(ctx, name, inputs, sink)
    await _say(sink, _workflow_note(outcome, language))
    await _finish(ctx, sink)
