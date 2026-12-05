"""Approval state machine for confirmed AI Agent write operations."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from uuid import UUID

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.memory.tokens import estimate_tokens
from wecanfindintern.agent.models import (
    AgentApprovalDecisionResult,
    AgentMessage,
    AgentSession,
)
from wecanfindintern.agent.presenter.replies import format_execution_reply
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.tools import run_tool


async def decide_agent_approval(
    repo: AgentRepository,
    deps: AgentDeps,
    approval_id: UUID,
    approved: bool,
    *,
    user_message: AgentMessage | None,
    session: AgentSession | None,
    require_session: Callable[[UUID], Awaitable[AgentSession]],
    record_turn_and_maintenance: Callable[[UUID], Awaitable[None]],
) -> AgentApprovalDecisionResult:
    """Approve or deny a pending write tool call, execute if approved, and record audit logs."""

    approval = await repo.get_approval(approval_id)
    if approval is None or approval.status != "pending":
        raise ToolError("approval_not_pending", "This approval is no longer pending.")
    session = session or await require_session(approval.session_id)
    if not approved:
        decided = await repo.decide_approval(approval_id, "denied")
        assert decided is not None
        reply = "Cancelled. Nothing was changed."
        assistant = await repo.add_message(
            session.id, "assistant", reply, token_count=estimate_tokens(reply)
        )
        await record_turn_and_maintenance(session.id)
        await repo.append_audit(
            session_id=session.id,
            user_intent=user_message.content[:500] if user_message else "deny",
            tool_name=approval.tool_name,
            arguments_summary=json.dumps(approval.arguments, ensure_ascii=False)[:500],
            approval_status="denied",
        )
        return AgentApprovalDecisionResult(
            message=assistant,
            tool_calls=[],
            approval=decided,
            session=session,
        )

    decided = await repo.decide_approval(approval_id, "approved")
    assert decided is not None
    try:
        result = await run_tool(
            approval.tool_name, approval.arguments, deps, phase="execute"
        )
        tool_error = None
    except ToolError as error:
        result = {"ok": False, "summary": f"{error.error_type}: {error}"}
        tool_error = f"{error.error_type}: {error}"
    except Exception as error:  # pragma: no cover - defensive
        result = {"ok": False, "summary": str(error)}
        tool_error = str(error)

    tool_call = await repo.add_tool_call(
        session_id=session.id,
        message_id=None,
        tool_name=approval.tool_name,
        arguments=approval.arguments,
        status="failed" if tool_error else "succeeded",
        result=result if not tool_error else None,
        error=tool_error,
    )
    reply = (
        format_execution_reply(approval.tool_name, result)
        if not tool_error
        else f"The action failed: {tool_error}"
    )
    assistant = await repo.add_message(
        session.id, "assistant", reply, token_count=estimate_tokens(reply)
    )
    await record_turn_and_maintenance(session.id)
    await repo.append_audit(
        session_id=session.id,
        user_intent=user_message.content[:500] if user_message else "approve",
        tool_name=approval.tool_name,
        arguments_summary=json.dumps(approval.arguments, ensure_ascii=False)[:500],
        approval_status="approved",
        result_summary=(result.get("summary") or "")[:500],
        error=tool_error,
    )
    return AgentApprovalDecisionResult(
        message=assistant,
        tool_calls=[tool_call],
        approval=decided,
        session=session,
    )
