"""Start, resume and cancel LangGraph workflows; forward their events to a turn."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langgraph.graph import StateGraph
from langgraph.types import Command

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.models import AgentWorkflow
from wecanfindintern.agent.runtime.checkpoint import CheckpointStore
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import TurnSink

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class WorkflowSpec:
    name: str
    title_en: str
    title_zh: str
    build: Callable[[], StateGraph]

    def title(self, language: str) -> str:
        return self.title_zh if language == "zh" else self.title_en


@dataclass(slots=True)
class WorkflowOutcome:
    workflow_id: UUID
    name: str
    status: str  # waiting | completed | failed | cancelled
    interrupt: dict[str, Any] | None = None
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


class WorkflowDriver:
    def __init__(self, registry: dict[str, WorkflowSpec], checkpoints: CheckpointStore) -> None:
        self.registry = registry
        self.checkpoints = checkpoints
        self._compiled: dict[str, Any] = {}

    def spec(self, name: str) -> WorkflowSpec:
        try:
            return self.registry[name]
        except KeyError as error:
            raise ToolError("unknown_workflow", f"Unknown workflow: {name}") from error

    def _graph(self, name: str):
        compiled = self._compiled.get(name)
        if compiled is None:
            if self.checkpoints.saver is None:
                raise ToolError("runtime_unavailable", "Workflow storage is not open.")
            compiled = self.spec(name).build().compile(checkpointer=self.checkpoints.saver)
            self._compiled[name] = compiled
        return compiled

    async def start(
        self, ctx: RunContext, name: str, inputs: dict[str, Any], sink: TurnSink
    ) -> WorkflowOutcome:
        spec = self.spec(name)
        workflow = await ctx.repo.create_workflow(
            ctx.session_id, name, title=spec.title(ctx.language)
        )
        ctx.workflow_id = workflow.id
        await sink.emit(
            {
                "type": "workflow",
                "workflow_id": str(workflow.id),
                "name": name,
                "title": workflow.title,
                "status": "running",
            }
        )
        state = {"language": ctx.language, **inputs}
        return await self._drive(ctx, name, workflow.id, state, sink)

    async def resume(
        self,
        ctx: RunContext,
        workflow: AgentWorkflow,
        interrupt_id: str,
        value: dict[str, Any],
        sink: TurnSink,
    ) -> WorkflowOutcome:
        if workflow.status != "waiting" or not workflow.waiting:
            raise ToolError("workflow_not_waiting", "This workflow is not waiting for input.")
        if workflow.waiting.get("interrupt_id") != interrupt_id:
            raise ToolError("stale_interrupt", "That question was already answered.")
        ctx.workflow_id = workflow.id
        await ctx.repo.update_workflow(workflow.id, status="running")
        return await self._drive(ctx, workflow.name, workflow.id, Command(resume=value), sink)

    async def cancel(self, ctx: RunContext, workflow: AgentWorkflow, sink: TurnSink | None) -> None:
        await ctx.repo.update_workflow(workflow.id, status="cancelled")
        await self.checkpoints.delete_threads([str(workflow.id)])
        if sink is not None:
            await sink.emit(
                {
                    "type": "workflow",
                    "workflow_id": str(workflow.id),
                    "name": workflow.name,
                    "title": workflow.title,
                    "status": "cancelled",
                }
            )

    async def _drive(
        self, ctx: RunContext, name: str, workflow_id: UUID, graph_input: Any, sink: TurnSink
    ) -> WorkflowOutcome:
        graph = self._graph(name)
        config = {"configurable": {"thread_id": str(workflow_id)}}
        try:
            async for _mode, chunk in graph.astream(
                graph_input, config, context=ctx, stream_mode=["custom", "updates"]
            ):
                if _mode == "custom" and isinstance(chunk, dict):
                    await sink.emit({**chunk, "workflow_id": str(workflow_id)})
        except ToolError as error:
            return await self._fail(ctx, name, workflow_id, error.error_type, str(error), sink)
        except Exception as error:
            logger.exception("Workflow %s failed", name)
            return await self._fail(ctx, name, workflow_id, type(error).__name__, str(error), sink)

        snapshot = await graph.aget_state(config)
        title = self.spec(name).title(ctx.language)
        if snapshot.interrupts:
            pending = snapshot.interrupts[0]
            value = pending.value if isinstance(pending.value, dict) else {"payload": pending.value}
            waiting = {
                "interrupt_id": pending.id,
                "kind": value.get("kind", "questions"),
                "payload": value.get("payload", {}),
            }
            await ctx.repo.update_workflow(workflow_id, status="waiting", waiting=waiting)
            await sink.emit(
                {
                    "type": "interrupt",
                    "workflow_id": str(workflow_id),
                    "workflow": name,
                    "title": title,
                    **waiting,
                }
            )
            return WorkflowOutcome(workflow_id, name, "waiting", interrupt=waiting)
        result = snapshot.values.get("result") or {}
        await ctx.repo.update_workflow(workflow_id, status="completed", result=result)
        await sink.emit(
            {
                "type": "workflow",
                "workflow_id": str(workflow_id),
                "name": name,
                "title": title,
                "status": "completed",
            }
        )
        return WorkflowOutcome(workflow_id, name, "completed", result=result)

    async def _fail(
        self,
        ctx: RunContext,
        name: str,
        workflow_id: UUID,
        error_type: str,
        message: str,
        sink: TurnSink,
    ) -> WorkflowOutcome:
        await ctx.repo.update_workflow(
            workflow_id, status="failed", error=f"{error_type}: {message}"[:1000]
        )
        await sink.emit(
            {
                "type": "workflow",
                "workflow_id": str(workflow_id),
                "name": name,
                "status": "failed",
                "error": public_error_text(error_type, ctx.language),
            }
        )
        return WorkflowOutcome(workflow_id, name, "failed", error=f"{error_type}: {message}")


def public_error_text(error_type: str, language: str) -> str:
    if error_type == "llm_config_missing":
        return (
            "请先在设置中选择 AI 模型并填写 API key。"
            if language == "zh"
            else "Choose an AI model and set its API key in Settings."
        )
    if error_type in {"llm_failed", "llm_invalid_output"}:
        return (
            "AI 模型没能完成这一步，请重试或换一个模型。"
            if language == "zh"
            else "The AI model could not complete this step. Try again or pick another model."
        )
    known = _KNOWN_ERRORS.get(error_type)
    if known:
        return known[0] if language == "zh" else known[1]
    return "这一步失败了，请重试。" if language == "zh" else "This step failed. Please try again."


_KNOWN_ERRORS = {
    "no_active_plan": (
        "你还没有进行中的学习计划。可以先让我做一次差距分析，生成一份计划。",
        "You have no active learning plan yet. Ask me for a gap analysis to create one.",
    ),
    "plan_not_found": (
        "没有找到这份学习计划，它可能已经被删除。",
        "That learning plan was not found; it may have been deleted.",
    ),
    "missing_targets": (
        "请先告诉我目标岗位或方向，再做差距分析。",
        "Tell me which roles you are aiming for before the gap analysis.",
    ),
    "job_not_found": (
        "没有找到这个岗位，它可能已经下架。",
        "That job was not found; it may have been taken down.",
    ),
    "invalid_profile": (
        "Profile 数据不完整，请先在 Profile 页面补全。",
        "The Profile is incomplete. Fill it in on the Profile page first.",
    ),
}
