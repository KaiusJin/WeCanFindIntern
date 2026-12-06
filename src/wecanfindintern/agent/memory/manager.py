"""Conversation memory: a token-bounded window plus a rolling summary.

The read path (``build_context``) makes no LLM calls. Maintenance compresses
old messages into the summary and hands new user messages to an optional
``knowledge_sink`` (the Wiki inbox), both in the background.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from wecanfindintern.agent.memory.config import settings
from wecanfindintern.agent.memory.models import (
    ConversationSummary,
    MaintenanceReport,
    MemoryMessage,
    WorkingContext,
)
from wecanfindintern.agent.memory.store import AgentMemoryStore
from wecanfindintern.agent.memory.summarizer import (
    build_rolling_summary,
    summary_text,
    summary_token_count,
)
from wecanfindintern.agent.memory.window import (
    select_window,
    should_compress,
    split_for_compression,
)

logger = logging.getLogger(__name__)

# Receives new user messages for knowledge extraction; returns nothing.
KnowledgeSink = Callable[[UUID, list[MemoryMessage], object], Awaitable[None]]


class AgentMemoryManager:
    def __init__(
        self,
        store: AgentMemoryStore | None = None,
        *,
        knowledge_sink: KnowledgeSink | None = None,
    ) -> None:
        self._store = store
        self.knowledge_sink = knowledge_sink
        self._maintenance_tasks: dict[UUID, asyncio.Task[MaintenanceReport]] = {}

    def store(self) -> AgentMemoryStore:
        if self._store is None:
            raise RuntimeError("AgentMemoryManager has no store configured.")
        return self._store

    async def build_context(self, session_id: UUID) -> WorkingContext:
        store = self.store()
        state = await store.load_session_state(session_id)
        messages = await store.load_messages_after(
            session_id,
            state.summary_covers_through_message_id,
            settings.window_fetch_limit,
        )
        selection = select_window(
            messages,
            max_tokens=settings.window_max_tokens,
            min_turns=settings.window_min_turns,
            max_turns=settings.window_max_turns,
            message_max_tokens=settings.window_message_max_tokens,
        )
        return WorkingContext(
            session_id=session_id,
            summary_text=state.summary_text,
            window=selection.window,
            window_token_count=selection.token_count,
            summary_token_count=state.summary_token_count,
            diagnostics={
                "summaryVersion": state.summary_version,
                "windowExcludedMessageCount": selection.excluded_message_count,
            },
        )

    async def record_turn(self, session_id: UUID) -> bool:
        """Mark the turn recorded; returns True when maintenance is due."""

        await self.store().touch_last_message(session_id)
        return await self.maintenance_due(session_id)

    async def maintenance_due(self, session_id: UUID) -> bool:
        store = self.store()
        state = await store.load_session_state(session_id)
        summary_backlog = await store.unsummarized_token_count(
            session_id, state.summary_covers_through_message_id
        )
        if should_compress(summary_backlog, settings.summary_trigger_tokens):
            return True
        if self.knowledge_sink is None:
            return False
        extraction_backlog = await store.unsummarized_token_count(
            session_id, state.extraction_covers_through_message_id
        )
        return extraction_backlog >= settings.extraction_min_new_tokens

    def schedule_maintenance(self, session_id: UUID, deps: object) -> None:
        """Start background maintenance once per session at a time."""

        running = self._maintenance_tasks.get(session_id)
        if running and not running.done():
            return
        task = asyncio.create_task(self.run_maintenance(session_id, deps))
        self._maintenance_tasks[session_id] = task
        task.add_done_callback(lambda _task: self._maintenance_tasks.pop(session_id, None))

    async def shutdown(self) -> None:
        tasks = list(self._maintenance_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._maintenance_tasks.clear()

    async def run_maintenance(self, session_id: UUID, deps: object) -> MaintenanceReport:
        state = await self.store().load_session_state(session_id)
        errors: list[str] = []
        summarized = False
        summary_version: int | None = None
        evicted_count = 0
        try:
            summarized, summary_version, evicted_count = await self._compress_if_needed(
                state, deps
            )
        except Exception as error:
            errors.append(f"summary: {str(error)[:500]}")
            logger.warning("Agent summary maintenance failed for %s: %s", session_id, error)
        try:
            await self._send_to_knowledge(state, deps)
        except Exception as error:
            errors.append(f"knowledge: {str(error)[:500]}")
            logger.warning("Agent knowledge extraction failed for %s: %s", session_id, error)
        return MaintenanceReport(
            session_id=session_id,
            summarized=summarized,
            summary_version=summary_version,
            evicted_message_count=evicted_count,
            errors=errors,
        )

    async def _compress_if_needed(self, state, deps) -> tuple[bool, int | None, int]:
        store = self.store()
        backlog_tokens = await store.unsummarized_token_count(
            state.session_id, state.summary_covers_through_message_id
        )
        if not should_compress(backlog_tokens, settings.summary_trigger_tokens):
            return False, None, 0
        messages = await store.load_messages_after(
            state.session_id, state.summary_covers_through_message_id, 200
        )
        evicted, _retained = split_for_compression(
            messages, retain_tokens=settings.summary_retain_tokens
        )
        if not evicted:
            return False, None, 0
        summary = await asyncio.to_thread(build_rolling_summary, deps, state.summary_json, evicted)
        text = summary_text(summary)
        llm_config = getattr(deps, "llm_config", None)
        saved = await store.save_summary(
            ConversationSummary(
                session_id=state.session_id,
                version=state.summary_version + 1,
                summary_text=text,
                summary_json=json.dumps(summary, ensure_ascii=False, separators=(",", ":")),
                token_count=summary_token_count(text),
                covered_message_count=len(evicted),
                covers_through_message_id=evicted[-1].id,
                provider=llm_config.provider if llm_config else "",
                model=llm_config.model_name if llm_config else "",
            ),
            expected_version=state.summary_version,
        )
        if not saved:
            return False, None, 0
        return True, state.summary_version + 1, len(evicted)

    async def _send_to_knowledge(self, state, deps) -> None:
        if self.knowledge_sink is None:
            return
        store = self.store()
        messages = await store.load_messages_after(
            state.session_id,
            state.extraction_covers_through_message_id,
            settings.extraction_max_messages,
        )
        if not messages:
            return
        user_messages = [message for message in messages if message.role == "user"]
        if user_messages:
            await self.knowledge_sink(state.session_id, user_messages, deps)
        await store.advance_extraction_watermark(state.session_id, messages[-1].id)


def render_context_sections(context: WorkingContext) -> list[str]:
    """Prompt-facing rendering of the conversation context."""

    sections: list[str] = []
    if context.summary_text:
        sections.append("## Conversation summary (state, not evidence)\n" + context.summary_text)
    if context.window:
        lines = [f"{message.role}: {message.content[:2000]}" for message in context.window]
        sections.append("## Recent conversation\n" + "\n".join(lines))
    return sections
