"""Confirm-then-run for write actions that need the user's approval.

Removing Tracker records and saving a Profile go through here: the action is
planned (preview), the user approves item by item, then it executes.
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from wecanfindintern.agent.presenter.replies import format_execution_reply, profile_field_label
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import emit_card, emit_text, say
from wecanfindintern.agent.runtime.interrupts import ask
from wecanfindintern.agent.tools import run_tool

CONFIRMABLE_ACTIONS = frozenset({"remove_from_tracker", "update_profile"})


class ConfirmState(TypedDict, total=False):
    language: str
    action: str
    arguments: dict[str, Any]
    preview: dict[str, Any]
    needs_approval: bool
    decision: dict[str, Any]
    result: dict[str, Any]


def approval_items(preview: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """Items to approve and whether they can be approved one by one."""

    if preview.get("action") == "remove_from_tracker":
        items = [
            {
                "id": record["application_id"],
                "label": f"{record.get('title') or ''} @ {record.get('company') or ''}".strip(" @"),
                "before": record.get("stage"),
                "after": "removed",
            }
            for record in preview.get("records", [])
            if record.get("status") == "ready"
        ]
        return items, True
    if preview.get("action") == "update_profile":
        items = [
            {
                "id": f"{index}",
                "label": profile_field_label(change.get("section"), change.get("field")),
                "before": change.get("old"),
                "after": change.get("new"),
            }
            for index, change in enumerate(preview.get("changes", []))
        ]
        return items, False
    return [], False


async def prepare(state: ConfirmState, runtime: Runtime[RunContext]) -> ConfirmState:
    result = await run_tool(state["action"], state["arguments"], runtime.context.deps, phase="plan")
    if not result.get("requires_approval"):
        language = state.get("language", "en")
        if not result.get("ok", True):
            emit_text(result.get("summary") or say(language, "操作没有成功。", "That failed."))
        elif state["action"] == "remove_from_tracker":
            emit_text(say(language, "Tracker 里没有找到这些记录。", "Not in the Tracker."))
        else:
            emit_text(say(language, "Profile 没有需要更改的地方。", "No Profile changes."))
        return {"needs_approval": False, "result": {"status": "nothing_to_do"}}
    return {"needs_approval": True, "preview": result.get("preview", {})}


def await_approval(state: ConfirmState) -> ConfirmState:
    items, partial = approval_items(state.get("preview", {}))
    language = state.get("language", "en")
    title = (
        say(language, "确认从 Tracker 移除", "Confirm removal from Tracker")
        if state["action"] == "remove_from_tracker"
        else say(language, "确认保存 Profile 修改", "Confirm Profile changes")
    )
    decision = ask("approval", {"title": title, "items": items, "partial": partial})
    return {"decision": decision}


async def execute(state: ConfirmState, runtime: Runtime[RunContext]) -> ConfirmState:
    language = state.get("language", "en")
    decision = state.get("decision") or {}
    items, partial = approval_items(state.get("preview", {}))
    all_ids = [item["id"] for item in items]
    approved = [item_id for item_id in decision.get("approved", []) if item_id in all_ids]
    if decision.get("approve_all"):
        approved = all_ids
    if not approved or (not partial and len(approved) < len(all_ids)):
        emit_text(say(language, "已取消，没有做任何更改。", "Cancelled. Nothing was changed."))
        return {"result": {"status": "rejected"}}
    arguments = dict(state["arguments"])
    if state["action"] == "remove_from_tracker":
        arguments = {"application_ids": approved}
    result = await run_tool(state["action"], arguments, runtime.context.deps, phase="execute")
    emit_text(format_execution_reply(state["action"], result, language))
    emit_card("action_result", {"action": state["action"], "data": result.get("data") or {}})
    return {"result": {"status": "executed", "summary": result.get("summary", "")}}


def _after_prepare(state: ConfirmState) -> str:
    return "await_approval" if state.get("needs_approval") else END


def build() -> StateGraph:
    graph = StateGraph(ConfirmState, context_schema=RunContext)
    graph.add_node("prepare", prepare)
    graph.add_node("await_approval", await_approval)
    graph.add_node("execute", execute)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", _after_prepare, ["await_approval", END])
    graph.add_edge("await_approval", "execute")
    graph.add_edge("execute", END)
    return graph
