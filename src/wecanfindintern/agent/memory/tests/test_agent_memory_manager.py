"""Memory manager: context assembly, maintenance due, and maintenance runs."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import wecanfindintern.agent.memory.manager as manager_module
from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.memory.manager import AgentMemoryManager, render_context_sections
from wecanfindintern.agent.memory.models import MemoryMessage, SessionMemoryState
from wecanfindintern.agent.memory.tokens import estimate_tokens
from wecanfindintern.llm.config import LlmConfig, LlmTiers


class FakeMemoryStore:
    def __init__(self):
        self.session_id = uuid4()
        self.state = SessionMemoryState(
            session_id=self.session_id,
            summary_text="Rolling summary so far.",
            summary_json='{"narrative":"Rolling summary so far."}',
            summary_version=1,
            summary_token_count=10,
            summary_covers_through_message_id=None,
            extraction_covers_through_message_id=None,
        )
        self.messages: list[MemoryMessage] = []
        self.saved_summaries = []
        self.extraction_watermark: UUID | None = None

    async def load_session_state(self, session_id):
        return self.state

    async def touch_last_message(self, session_id):
        return None

    async def load_messages_after(self, session_id, after_message_id, limit):
        return self.messages[:limit]

    async def unsummarized_token_count(self, session_id, after_message_id):
        return sum(m.token_count for m in self.messages)

    async def save_summary(self, summary, expected_version):
        self.saved_summaries.append(summary)
        return True

    async def advance_extraction_watermark(self, session_id, through_message_id):
        self.extraction_watermark = through_message_id


def _message(content: str, *, index: int = 0) -> MemoryMessage:
    return MemoryMessage(
        id=uuid4(),
        session_id=UUID(int=1),
        role="user" if index % 2 == 0 else "assistant",
        content=content,
        token_count=estimate_tokens(content),
        created_at=datetime.now(UTC) + timedelta(seconds=index),
    )


def _deps() -> AgentDeps:
    return AgentDeps(
        job_repo=None,
        tracker_repo=None,
        profile_repo=None,
        waterlooworks=None,
        llm=LlmTiers.single(
            LlmConfig(provider="DeepSeek", model_name="deepseek-chat", api_key="x")
        ),
    )


def test_build_context_assembles_summary_and_window():
    store = FakeMemoryStore()
    store.messages = [_message(f"turn {i}", index=i) for i in range(5)]
    manager = AgentMemoryManager(store=store)

    context = asyncio.run(manager.build_context(store.session_id))
    assert context.summary_text == "Rolling summary so far."
    assert [m.content for m in context.window][-1] == "turn 4"
    assert context.diagnostics["summaryVersion"] == 1
    sections = render_context_sections(context)
    assert sections[0].startswith("## Conversation summary")
    assert "user: turn 0" in sections[1]


def test_maintenance_due_only_counts_knowledge_backlog_with_a_sink(monkeypatch):
    store = FakeMemoryStore()
    store.messages = [_message("I built a Kafka pipeline at work " * 10, index=0)]
    monkeypatch.setattr(manager_module.settings, "summary_trigger_tokens", 10_000)
    monkeypatch.setattr(manager_module.settings, "extraction_min_new_tokens", 20)

    assert asyncio.run(AgentMemoryManager(store=store).record_turn(store.session_id)) is False

    async def sink(session_id, messages, deps):
        return None

    manager = AgentMemoryManager(store=store, knowledge_sink=sink)
    assert asyncio.run(manager.record_turn(store.session_id)) is True


def test_run_maintenance_compresses_and_sends_user_messages(monkeypatch):
    store = FakeMemoryStore()
    store.messages = [_message(f"message number {i} " * 30, index=i) for i in range(8)]
    monkeypatch.setattr(manager_module.settings, "summary_trigger_tokens", 300)
    monkeypatch.setattr(manager_module.settings, "summary_retain_tokens", 150)
    monkeypatch.setattr(
        manager_module,
        "build_rolling_summary",
        lambda deps, previous, evicted: {"narrative": f"{len(evicted)} messages"},
    )
    received: list[list[MemoryMessage]] = []

    async def sink(session_id, messages, deps):
        received.append(messages)

    manager = AgentMemoryManager(store=store, knowledge_sink=sink)
    report = asyncio.run(manager.run_maintenance(store.session_id, _deps()))

    assert report.summarized is True
    assert report.summary_version == 2
    assert store.saved_summaries[0].provider == "DeepSeek"
    assert received and all(m.role == "user" for m in received[0])
    assert store.extraction_watermark == store.messages[-1].id


def test_run_maintenance_reports_sink_errors(monkeypatch):
    store = FakeMemoryStore()
    store.messages = [_message("hello", index=0)]

    async def sink(session_id, messages, deps):
        raise RuntimeError("boom")

    manager = AgentMemoryManager(store=store, knowledge_sink=sink)
    report = asyncio.run(manager.run_maintenance(store.session_id, _deps()))
    assert report.errors and report.errors[0].startswith("knowledge:")
    assert store.extraction_watermark is None
