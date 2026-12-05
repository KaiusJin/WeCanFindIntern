"""Agent orchestration: iterative planning, confirmed write execution, replies."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from typing import Any
from uuid import UUID

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.memory.config import settings as memory_settings
from wecanfindintern.agent.memory.models import WorkingContext
from wecanfindintern.agent.memory.tokens import estimate_tokens
from wecanfindintern.agent.models import (
    AgentApproval,
    AgentApprovalDecisionResult,
    AgentMessage,
    AgentSession,
    AgentToolCall,
    AgentTurnResult,
)
from wecanfindintern.agent.planner.fast_path import (
    ADD_INTO_TRACKER_INTENT,
    _detect_decision,
    _fast_add_into_tracker_plan,
    _fast_analyse_jobs_plan,
    _fast_compare_jobs_plan,
    _fast_recommend_plan,
    _recommendation_analysis_calls,
)
from wecanfindintern.agent.planner.llm_planner import (
    plan_turn,
)
from wecanfindintern.agent.presenter.replies import (
    _approval_reply,
    _compose_prompts,
    _planner_failure_reply,
    _response_language,
    _tool_feedback,
    _tool_reply_failure,
    _tool_result_summary,
    analysis_reply,
    comparison_reply,
    format_execution_reply,
)
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.tools import is_write_tool, run_tool
from wecanfindintern.llm.gateway import LLMError, stream_text

MAX_PLANNING_ROUNDS = 3
MAX_FEEDBACK_CHARS = 6000

logger = logging.getLogger(__name__)

def _call_key(name: str, arguments: dict[str, Any]) -> str:
    """Canonical identity of a planned tool call, for duplicate detection."""

    try:
        canonical = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        canonical = repr(arguments)
    return f"{name}:{canonical}"



class AgentOrchestrator:
    def __init__(self, repo: AgentRepository, deps: AgentDeps) -> None:
        self.repo = repo
        self.deps = deps

    async def process_message(
        self,
        session_id: UUID,
        content: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> AgentTurnResult:
        """Run one turn to completion; consumes the streaming generator."""

        result: AgentTurnResult | None = None
        async for event in self.process_message_stream(session_id, content, context=context):
            if event["type"] == "done":
                result = AgentTurnResult(**event["result"])
        if result is None:
            raise ToolError("llm_failed", "Agent turn ended without a result.")
        return result

    async def process_message_stream(
        self,
        session_id: UUID,
        content: str,
        *,
        context: dict[str, Any] | None = None,
    ):
        """Yield turn events as they happen.

        Event types: ``tool`` (a tool call finished), ``approval`` (a write
        preview is waiting), ``text_delta`` (a chunk of the assistant reply),
        ``done`` (the full AgentTurnResult payload).
        """

        turn_started = time.perf_counter()
        session = await self._require_session(session_id)
        user_message = await self.repo.add_message(
            session_id, "user", content, token_count=estimate_tokens(content)
        )
        await self.repo.touch_session(session_id)
        if session.title == "New conversation":
            title = re.sub(r"\s+", " ", content.strip())[:60]
            session = (await self.repo.update_session_title(session_id, title)) or session

        pending = await self.repo.list_pending_approvals(session_id)
        decision = _detect_decision(content) if pending else None
        if decision is not None:
            decision_result = await self._decide(
                pending[0].id,
                decision,
                user_message=user_message,
                session=session,
            )
            for tool_call in decision_result.tool_calls:
                yield {
                    "type": "tool",
                    "tool_call": tool_call.model_dump(mode="json"),
                }
            yield {
                "type": "text_delta",
                "delta": decision_result.message.content,
            }
            yield {"type": "done", "result": decision_result.model_dump(mode="json")}
            return

        history = await self.repo.list_messages(session_id, limit=40)
        recent_tool_calls: list[AgentToolCall] = []
        if ADD_INTO_TRACKER_INTENT.search(content):
            recent_tool_calls = await self.repo.list_tool_calls(session_id, limit=12)
        fast_add_plan = _fast_add_into_tracker_plan(
            content,
            context=context,
            recent_tool_calls=recent_tool_calls,
        )
        fast_compare_plan = _fast_compare_jobs_plan(content, context=context)
        fast_analyse_plan = _fast_analyse_jobs_plan(content, context=context)
        working_context = None
        if self.deps.memory is not None:
            working_context = await self.deps.memory.build_context(session_id, content)

        tool_call_records: list[dict[str, Any]] = []
        pending_approval: AgentApproval | None = None
        tool_summaries: list[str] = []
        direct_reply: str | None = None
        immediate_done = False
        executed_keys: set[str] = set()
        feedback_blocks: list[str] = []
        last_plan_reply = ""
        planner_returned_final = False
        rounds_run = 0

        for round_number in range(1, MAX_PLANNING_ROUNDS + 1):
            rounds_run = round_number
            plan = (
                fast_add_plan
                if round_number == 1 and fast_add_plan is not None
                else (
                    fast_compare_plan
                    if round_number == 1 and fast_compare_plan is not None
                    else (
                        fast_analyse_plan
                        if round_number == 1 and fast_analyse_plan is not None
                        else (
                            _fast_recommend_plan(content)
                            if round_number == 1 and not pending
                            else None
                        )
                    )
                )
            )
            if plan is None:
                plan_started = time.perf_counter()
                try:
                    plan = await asyncio.to_thread(
                        plan_turn,
                        llm_config=self.deps,
                        user_message=content,
                        history=history,
                        context=context,
                        pending_approval=pending[0] if pending else None,
                        working_context=working_context,
                        tool_feedback=feedback_blocks,
                        round_number=round_number,
                    )
                    logger.info(
                        "Agent planning round completed: session=%s round=%s elapsed_ms=%s",
                        session_id,
                        round_number,
                        round((time.perf_counter() - plan_started) * 1000),
                    )
                except LLMError as error:
                    if round_number == 1:
                        logger.warning(
                            "Agent model could not plan the first round; returning a "
                            "conversation fallback: provider=%s model=%s error=%s",
                            error.provider,
                            error.model,
                            error,
                        )
                        last_plan_reply = _planner_failure_reply(content)
                    break  # keep the results already gathered this turn
                except ToolError as error:
                    if error.error_type == "planner_invalid_output":
                        logger.warning(
                            "Planner output remained invalid after repair; using a "
                            "public-safe fallback: round=%s has_tool_results=%s",
                            round_number,
                            bool(tool_summaries),
                        )
                        if round_number == 1 and not tool_summaries:
                            last_plan_reply = _planner_failure_reply(content)
                        break
                    if round_number == 1 or not tool_summaries:
                        raise
                    logger.warning(
                        "Planner continuation failed after successful tools; "
                        "preserving results: round=%s error_type=%s error=%s",
                        round_number,
                        error.error_type,
                        error,
                    )
                    break
            last_plan_reply = plan["reply"]
            planned_calls = [planned for planned in plan["tool_calls"] if isinstance(planned, dict)]
            fresh_calls: list[dict[str, Any]] = []
            for planned in planned_calls:
                name = str(planned.get("name", ""))
                arguments = planned.get("arguments") or {}
                if not isinstance(arguments, dict):
                    arguments = {}
                elif name == "analyse_job":
                    arguments = {
                        **arguments,
                        "response_language": _response_language(content),
                    }
                key = _call_key(name, arguments)
                if key in executed_keys:
                    tool_call_records.append(
                        {
                            "tool_name": name,
                            "arguments": arguments,
                            "status": "failed",
                            "error": "duplicate_tool_call: identical call already ran this turn",
                        }
                    )
                    tool_summaries.append(f"{name}: skipped (duplicate call)")
                    continue
                executed_keys.add(key)
                fresh_calls.append({"name": name, "arguments": arguments})
            if not fresh_calls:
                planner_returned_final = not planned_calls and bool(last_plan_reply.strip())
                break  # empty plan (final reply) or all calls were duplicates

            # Independent read tools run concurrently; writes stay sequential.
            read_calls = [call for call in fresh_calls if not is_write_tool(call["name"])]
            write_calls = [call for call in fresh_calls if is_write_tool(call["name"])]
            tools_started = time.perf_counter()
            read_results = await asyncio.gather(
                *(
                    run_tool(call["name"], call["arguments"], self.deps, phase="plan")
                    for call in read_calls
                ),
                return_exceptions=True,
            )

            write_pending = False
            recommend_done = False
            comparison_done = False
            analysis_done = False
            recommendation_analysis_calls: list[dict[str, Any]] = []
            planned_results = list(zip(read_calls, read_results, strict=True))
            planned_results += [(call, None) for call in write_calls]
            for call, gathered in planned_results:
                name = call["name"]
                arguments = call["arguments"]
                try:
                    if is_write_tool(name):
                        result = await run_tool(name, arguments, self.deps, phase="plan")
                        if result.get("requires_approval"):
                            pending_approval = await self.repo.create_approval(
                                session_id=session_id,
                                tool_name=name,
                                arguments=arguments,
                                preview=result.get("preview", {}),
                            )
                            tool_summaries.append(
                                f"{name}: {result.get('summary', '')} (awaiting approval)"
                            )
                            record = {
                                "tool_name": name,
                                "arguments": arguments,
                                "status": "awaiting_approval",
                                "result": result.get("preview", {}),
                            }
                            tool_call_records.append(record)
                            yield {"type": "tool", "tool_call": record}
                            write_pending = True
                            continue
                    else:
                        result = gathered
                    if isinstance(result, BaseException):
                        raise result
                    tool_summaries.append(
                        f"{name}: {result.get('summary', '')} | "
                        f"{_tool_result_summary(name, result)}"
                    )
                    record = {
                        "tool_name": name,
                        "arguments": arguments,
                        "status": "succeeded",
                        "result": result,
                    }
                    tool_call_records.append(record)
                    feedback_blocks.append(_tool_feedback(name, result))
                    yield {"type": "tool", "tool_call": record}
                    if name == "recommend_jobs":
                        recommend_done = True
                        recommendation_analysis_calls = _recommendation_analysis_calls(
                            result,
                            response_language=_response_language(content),
                        )
                    elif name == "compare_jobs":
                        direct_reply = comparison_reply(result, content)
                        comparison_done = True
                    elif name == "analyse_job":
                        analysis_done = True
                    elif name in {"add_into_tracker", "update_tracker_stage"}:
                        direct_reply = format_execution_reply(name, result)
                        immediate_done = True
                except ToolError as error:
                    tool_call_records.append(
                        {
                            "tool_name": name,
                            "arguments": arguments,
                            "status": "failed",
                            "error": f"{error.error_type}: {error}",
                        }
                    )
                    tool_summaries.append(f"{name}: failed ({error.error_type}: {error})")
                    yield {"type": "tool", "tool_call": tool_call_records[-1]}
                except Exception as error:  # pragma: no cover - defensive
                    tool_call_records.append(
                        {
                            "tool_name": name,
                            "arguments": arguments,
                            "status": "failed",
                            "error": str(error),
                        }
                    )
                    tool_summaries.append(f"{name}: failed ({error})")
                    yield {"type": "tool", "tool_call": tool_call_records[-1]}

            analysis_calls: list[dict[str, Any]] = []
            for call in recommendation_analysis_calls:
                key = _call_key(call["name"], call["arguments"])
                if key in executed_keys:
                    continue
                executed_keys.add(key)
                analysis_calls.append(call)
            if analysis_calls:
                analysis_results = await asyncio.gather(
                    *(
                        run_tool(call["name"], call["arguments"], self.deps, phase="plan")
                        for call in analysis_calls
                    ),
                    return_exceptions=True,
                )
                for call, result in zip(analysis_calls, analysis_results, strict=True):
                    name = call["name"]
                    arguments = call["arguments"]
                    if isinstance(result, BaseException):
                        error_type = (
                            result.error_type
                            if isinstance(result, ToolError)
                            else type(result).__name__
                        )
                        record = {
                            "tool_name": name,
                            "arguments": arguments,
                            "status": "failed",
                            "error": f"{error_type}: {result}",
                        }
                        tool_summaries.append(f"{name}: failed ({error_type}: {result})")
                    else:
                        record = {
                            "tool_name": name,
                            "arguments": arguments,
                            "status": "succeeded",
                            "result": result,
                        }
                        tool_summaries.append(
                            f"{name}: {result.get('summary', '')} | "
                            f"{_tool_result_summary(name, result)}"
                        )
                        feedback_blocks.append(_tool_feedback(name, result))
                        analysis_done = True
                    tool_call_records.append(record)
                    yield {"type": "tool", "tool_call": record}

            if (
                write_pending
                or recommend_done
                or comparison_done
                or analysis_done
                or immediate_done
            ):
                logger.info(
                    "Agent tool round completed: session=%s round=%s calls=%s "
                    "elapsed_ms=%s stop_reason=%s",
                    session_id,
                    round_number,
                    len(fresh_calls),
                    round((time.perf_counter() - tools_started) * 1000),
                    "approval"
                    if write_pending
                    else "recommendation"
                    if recommend_done
                    else "comparison"
                    if comparison_done
                    else "analysis"
                    if analysis_done
                    else "immediate_action",
                )
                break
            logger.info(
                "Agent tool round completed: session=%s round=%s calls=%s elapsed_ms=%s",
                session_id,
                round_number,
                len(fresh_calls),
                round((time.perf_counter() - tools_started) * 1000),
            )
            if sum(len(block) for block in feedback_blocks) > MAX_FEEDBACK_CHARS:
                break

        analysis_results = [
            record["result"]
            for record in tool_call_records
            if record["tool_name"] == "analyse_job"
            and record["status"] == "succeeded"
            and isinstance(record.get("result"), dict)
        ]
        failed_analysis_count = sum(
            1
            for record in tool_call_records
            if record["tool_name"] == "analyse_job" and record["status"] == "failed"
        )
        sink: dict[str, str] = {}
        if pending_approval is not None:
            reply = _approval_reply(content)
            yield {"type": "text_delta", "delta": reply}
        elif direct_reply is not None and len(tool_call_records) == 1:
            reply = direct_reply
            for index in range(0, len(reply), 120):
                yield {"type": "text_delta", "delta": reply[index : index + 120]}
        elif analysis_results and not recommend_done:
            reply = analysis_reply(
                analysis_results,
                content,
                failed_count=failed_analysis_count,
            )
            for index in range(0, len(reply), 120):
                yield {"type": "text_delta", "delta": reply[index : index + 120]}
        elif planner_returned_final:
            reply = last_plan_reply
            for index in range(0, len(reply), 120):
                yield {"type": "text_delta", "delta": reply[index : index + 120]}
        elif tool_summaries:
            fallback = _tool_reply_failure(content)
            try:
                async for event in self._stream_reply_events(
                    user_message=content,
                    tool_summaries=tool_summaries,
                    context=context,
                    awaiting_approval=False,
                    working_context=working_context,
                    fallback=fallback,
                    sink=sink,
                ):
                    yield event
            except (ToolError, LLMError):
                reply = fallback
                if fallback:
                    yield {"type": "text_delta", "delta": fallback}
            else:
                reply = sink["reply"]
        else:
            reply = last_plan_reply
            if reply:
                yield {"type": "text_delta", "delta": reply}

        assistant = await self.repo.add_message(
            session_id, "assistant", reply, token_count=estimate_tokens(reply)
        )
        await self._record_turn_and_maintenance(session_id)
        tool_calls: list[AgentToolCall] = []
        for record in tool_call_records:
            tool_calls.append(
                await self.repo.add_tool_call(
                    session_id=session_id,
                    message_id=assistant.id,
                    tool_name=record["tool_name"],
                    arguments=record["arguments"],
                    status=record["status"],
                    result=record.get("result"),
                    error=record.get("error"),
                )
            )
        await self.repo.append_audit(
            session_id=session_id,
            user_intent=content[:500],
            tool_name=",".join(str(record["tool_name"]) for record in tool_call_records) or None,
            arguments_summary=json.dumps(
                [record["arguments"] for record in tool_call_records],
                ensure_ascii=False,
            )[:500],
            approval_status=pending_approval.status if pending_approval else None,
            result_summary="; ".join(tool_summaries)[:500],
        )
        turn_result = AgentTurnResult(
            message=assistant,
            tool_calls=tool_calls,
            pending_approval=pending_approval,
            session=session,
        )
        logger.info(
            "Agent turn completed: session=%s rounds=%s tools=%s approval=%s elapsed_ms=%s",
            session_id,
            rounds_run,
            len(tool_call_records),
            pending_approval is not None,
            round((time.perf_counter() - turn_started) * 1000),
        )
        yield {"type": "done", "result": turn_result.model_dump(mode="json")}

    async def _stream_reply_events(
        self,
        *,
        user_message: str,
        tool_summaries: list[str],
        context: dict[str, Any] | None,
        awaiting_approval: bool,
        working_context: WorkingContext | None,
        fallback: str,
        sink: dict[str, str],
    ):
        """Yield ``text_delta`` events from a streaming compose call.

        The provider SDK is synchronous, so the stream is consumed on a
        worker thread and forwarded through an asyncio queue. Raises when
        nothing was produced; ``sink["reply"]`` always receives the full
        reply text.
        """

        config = self.deps.llm_config
        if config is None:
            raise ToolError("llm_config_missing", "AI model configuration is required.")
        system_prompt, user_prompt = _compose_prompts(
            user_message=user_message,
            tool_summaries=tool_summaries,
            context=context,
            awaiting_approval=awaiting_approval,
            working_context=working_context,
            streaming=True,
        )
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        chunks: list[str] = []
        errors: list[Exception] = []

        def produce() -> None:
            try:
                for piece in stream_text(
                    provider=config.provider,
                    model_name=config.model_name,
                    api_key=config.api_key,
                    api_base=config.api_base,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                ):
                    chunks.append(piece)
                    loop.call_soon_threadsafe(queue.put_nowait, piece)
            except Exception as error:  # re-raised after the queue drains
                errors.append(error)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=produce, daemon=True).start()
        while True:
            piece = await queue.get()
            if piece is None:
                break
            yield {"type": "text_delta", "delta": piece}
        if errors and not chunks:
            raise errors[0]
        if errors:
            logger.warning("Reply stream failed mid-generation: %s", errors[0])
        sink["reply"] = "".join(chunks).strip() or fallback
        if sink["reply"] == fallback and fallback:
            yield {"type": "text_delta", "delta": fallback}

    async def _record_turn_and_maintenance(self, session_id: UUID) -> None:
        if self.deps.memory is None:
            return
        maintenance_due = await self.deps.memory.record_turn(session_id)
        if not maintenance_due:
            return
        if self.deps.llm_config is None:
            return
        if memory_settings.maintenance_inline:
            await self.deps.memory.run_maintenance(session_id, self.deps)
        else:
            self.deps.memory.schedule_maintenance(session_id, self.deps)

    async def decide_approval(
        self, approval_id: UUID, approved: bool
    ) -> AgentApprovalDecisionResult:
        return await self._decide(approval_id, approved, user_message=None, session=None)

    async def _decide(
        self,
        approval_id: UUID,
        approved: bool,
        *,
        user_message: AgentMessage | None,
        session: AgentSession | None,
    ) -> AgentApprovalDecisionResult:
        approval = await self.repo.get_approval(approval_id)
        if approval is None or approval.status != "pending":
            raise ToolError("approval_not_pending", "This approval is no longer pending.")
        session = session or await self._require_session(approval.session_id)
        if not approved:
            decided = await self.repo.decide_approval(approval_id, "denied")
            assert decided is not None
            reply = "Cancelled. Nothing was changed."
            assistant = await self.repo.add_message(
                session.id, "assistant", reply, token_count=estimate_tokens(reply)
            )
            await self._record_turn_and_maintenance(session.id)
            await self.repo.append_audit(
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

        decided = await self.repo.decide_approval(approval_id, "approved")
        assert decided is not None
        try:
            result = await run_tool(
                approval.tool_name, approval.arguments, self.deps, phase="execute"
            )
            tool_error = None
        except ToolError as error:
            result = {"ok": False, "summary": f"{error.error_type}: {error}"}
            tool_error = f"{error.error_type}: {error}"
        except Exception as error:  # pragma: no cover - defensive
            result = {"ok": False, "summary": str(error)}
            tool_error = str(error)

        tool_call = await self.repo.add_tool_call(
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
        assistant = await self.repo.add_message(
            session.id, "assistant", reply, token_count=estimate_tokens(reply)
        )
        await self._record_turn_and_maintenance(session.id)
        await self.repo.append_audit(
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

    async def _require_session(self, session_id: UUID) -> AgentSession:
        session = await self.repo.get_session(session_id)
        if session is None:
            raise ToolError("session_not_found", "Agent session not found.")
        return session
