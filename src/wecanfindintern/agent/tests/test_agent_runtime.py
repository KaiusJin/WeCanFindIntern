"""End-to-end tests for the Agent v2 runtime: turns, workflows, checkpoints, SSE replay."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from wecanfindintern.agent.api import agent_router
from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.conversation.turn import handle_message, handle_resume
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime import llm as runtime_llm
from wecanfindintern.agent.runtime.checkpoint import CheckpointStore
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.driver import WorkflowDriver
from wecanfindintern.agent.runtime.manager import TurnBusyError, TurnManager
from wecanfindintern.agent.workflows import workflow_registry
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.llm.config import LlmConfig, LlmTiers
from wecanfindintern.platform.config import Settings
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.tracker.models import TrackerCreateRequest
from wecanfindintern.tracker.repository import TrackerRepository


def _make_db(tmp_path: Path) -> Database:
    return Database(
        Settings(
            user_db_path=tmp_path / "user.sqlite3",
            catalog_db_path=tmp_path / "catalog.sqlite3",
            schema_dir=DEFAULT_SCHEMA_DIR,
        )
    )


def _fake_tiers() -> LlmTiers:
    cfg = LlmConfig(provider="openai", model_name="gpt-4o-mini", api_key="test-key")
    return LlmTiers(fast=cfg, deep=cfg)


def _make_deps(db: Database | None = None, *, llm: LlmTiers | None = None) -> AgentDeps:
    if db is None:
        return AgentDeps(
            job_repo=None,  # type: ignore[arg-type]
            tracker_repo=None,  # type: ignore[arg-type]
            profile_repo=None,  # type: ignore[arg-type]
            waterlooworks=None,
            llm=llm,
        )
    return AgentDeps(
        job_repo=JobReadRepository(db.catalog),
        tracker_repo=TrackerRepository(db.user),
        profile_repo=ProfileRepository(db.user),
        waterlooworks=None,
        llm=llm,
    )


async def _seed_tracker(
    db: Database, title: str = "Backend Intern", company: str = "Acme"
) -> str:
    tracker = TrackerRepository(db.user)
    record = await tracker.create_application(
        TrackerCreateRequest(
            title=title,
            company_name=company,
            source_type="manual",
        )
    )
    return str(record.id)


# --------------------------------------------------------------------------- structured()


class _SampleSchema(BaseModel):
    intent: str
    count: int


def test_structured_unwraps_and_repairs(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_call(_config, _system, user, _timeout, _use_cache):
        calls.append(user)
        if len(calls) == 1:
            return SimpleNamespace(data={"intent": "search", "count": "not-an-int"})
        return SimpleNamespace(data={"_SampleSchema": {"intent": "search", "count": 3}})

    monkeypatch.setattr(runtime_llm, "_call", fake_call)
    deps = _make_deps(llm=_fake_tiers())
    parsed = asyncio.run(
        runtime_llm.structured(deps, _SampleSchema, system="sys", user="first prompt")
    )
    assert parsed == _SampleSchema(intent="search", count=3)
    assert len(calls) == 2
    assert "Validation errors" in calls[1]


def test_structured_raises_after_failed_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_call(_config, _system, _user, _timeout, _use_cache):
        return SimpleNamespace(data={"wrong": True})

    monkeypatch.setattr(runtime_llm, "_call", fake_call)
    deps = _make_deps(llm=_fake_tiers())
    with pytest.raises(ToolError) as exc_info:
        asyncio.run(runtime_llm.structured(deps, _SampleSchema, system="sys", user="u"))
    assert exc_info.value.error_type == "llm_invalid_output"


# --------------------------------------------------------------------------- runtime + SQLite


def test_turn_manager_persists_replays_and_rejects_concurrent(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        try:
            repo = AgentRepository(db.user)
            manager = TurnManager(repo)
            session = await repo.create_session(title="Replay test")

            gate = asyncio.Event()

            async def slow_work(sink):
                await sink.emit({"type": "text_delta", "delta": "part-1"})
                await gate.wait()
                await sink.emit({"type": "text_delta", "delta": "part-2"})
                await sink.emit({"type": "done"})

            turn = await manager.start(session.id, "message", slow_work)
            assert manager.busy(session.id)

            with pytest.raises(TurnBusyError):
                await manager.start(session.id, "message", slow_work)

            gate.set()
            await manager.wait(turn.id)
            assert not manager.busy(session.id)

            all_events = [e async for e in manager.events(turn.id, after=0)]
            types = [e["type"] for e in all_events]
            assert types == ["turn.started", "text_delta", "text_delta", "done", "turn.finished"]

            replayed = [e async for e in manager.events(turn.id, after=2)]
            assert [e["seq"] for e in replayed] == [3, 4, 5]

            saved = await repo.get_turn(turn.id)
            assert saved is not None and saved.status == "completed"
        finally:
            await db.close()

    asyncio.run(scenario())


def test_workflow_interrupt_survives_checkpoint_reopen_and_executes(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        ckpt_path = tmp_path / "checkpoints.sqlite3"
        try:
            app_id = await _seed_tracker(db, title="ML Intern", company="Shopify")
            repo = AgentRepository(db.user)
            tracker = TrackerRepository(db.user)
            deps = _make_deps(db)
            session = await repo.create_session(title="Confirm test")

            # Phase 1: start confirm_action -> interrupts with approval
            checkpoints_1 = CheckpointStore(ckpt_path)
            await checkpoints_1.open()
            driver_1 = WorkflowDriver(workflow_registry(), checkpoints_1)
            manager_1 = TurnManager(repo)

            async def start_work(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver_1.start(
                    ctx,
                    "confirm_action",
                    {"action": "remove_from_tracker", "arguments": {"application_ids": [app_id]}},
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "approval"

            turn_1 = await manager_1.start(session.id, "start", start_work)
            await manager_1.wait(turn_1.id)
            await checkpoints_1.close()

            waiting = await repo.waiting_workflow(session.id)
            assert waiting is not None
            assert waiting.status == "waiting"
            assert waiting.waiting is not None
            interrupt_id = waiting.waiting["interrupt_id"]
            assert await tracker.get_application(app_id) is not None

            # Phase 2: reopen checkpoints (simulates restart) and resume with approval
            checkpoints_2 = CheckpointStore(ckpt_path)
            await checkpoints_2.open()
            driver_2 = WorkflowDriver(workflow_registry(), checkpoints_2)
            manager_2 = TurnManager(repo)

            async def resume_work(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                await handle_resume(
                    ctx,
                    sink,
                    driver_2,
                    workflow=waiting,
                    interrupt_id=interrupt_id,
                    value={"approved": [app_id]},
                    language="en",
                )

            turn_2 = await manager_2.start(session.id, "resume", resume_work)
            await manager_2.wait(turn_2.id)
            await checkpoints_2.close()

            events_2 = [e async for e in manager_2.events(turn_2.id, after=0)]
            assert any(
                e["type"] == "card" and e["card"]["kind"] == "action_result" for e in events_2
            )
            assert any(e["type"] == "workflow" and e["status"] == "completed" for e in events_2)

            finished = await repo.get_workflow(waiting.id)
            assert finished is not None and finished.status == "completed"
            assert await tracker.get_application(app_id) is None
        finally:
            await db.close()

    asyncio.run(scenario())


def test_free_text_cancel_cancels_waiting_workflow(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        ckpt_path = tmp_path / "checkpoints.sqlite3"
        try:
            app_id = await _seed_tracker(db, title="SWE Intern", company="Stripe")
            repo = AgentRepository(db.user)
            tracker = TrackerRepository(db.user)
            deps = _make_deps(db)
            session = await repo.create_session(title="Cancel test")
            checkpoints = CheckpointStore(ckpt_path)
            await checkpoints.open()
            try:
                driver = WorkflowDriver(workflow_registry(), checkpoints)
                manager = TurnManager(repo)

                async def start_work(sink):
                    ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                    await driver.start(
                        ctx,
                        "confirm_action",
                        {
                            "action": "remove_from_tracker",
                            "arguments": {"application_ids": [app_id]},
                        },
                        sink,
                    )

                t1 = await manager.start(session.id, "start", start_work)
                await manager.wait(t1.id)
                waiting = await repo.waiting_workflow(session.id)
                assert waiting is not None

                async def cancel_msg(sink):
                    ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                    await handle_message(ctx, sink, driver, content="cancel", attached=[])

                t2 = await manager.start(session.id, "message", cancel_msg)
                await manager.wait(t2.id)

                updated = await repo.get_workflow(waiting.id)
                assert updated is not None and updated.status == "cancelled"
                assert await tracker.get_application(app_id) is not None
            finally:
                await checkpoints.close()
        finally:
            await db.close()

    asyncio.run(scenario())


# --------------------------------------------------------------------------- FastAPI SSE / REST


def _parse_sse(body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in body.split("\n\n"):
        data_lines = [line[5:].strip() for line in block.splitlines() if line.startswith("data:")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


def test_agent_api_session_turn_sse_resume_and_delete(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    checkpoints = CheckpointStore(tmp_path / "api_checkpoints.sqlite3")
    seeded_id: list[str] = []

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.open()
        await checkpoints.open()
        app.state.database = db
        app.state.agent_memory = None
        app.state.agent_turns = TurnManager(AgentRepository(db.user))
        app.state.agent_workflows = WorkflowDriver(workflow_registry(), checkpoints)
        app.state.waterlooworks = None
        seeded_id.append(await _seed_tracker(db, title="Data Intern", company="Datadog"))
        try:
            yield
        finally:
            await app.state.agent_turns.shutdown()
            await checkpoints.close()
            await db.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(agent_router)

    with TestClient(app) as client:
        app_id = seeded_id[0]
        created = client.post("/api/v1/agent/sessions")
        assert created.status_code == 201
        session_id = created.json()["session"]["id"]

        # Start confirm_action workflow via REST
        started = client.post(
            "/api/v1/agent/workflows/start/confirm_action",
            json={
                "session_id": session_id,
                "input": {
                    "action": "remove_from_tracker",
                    "arguments": {"application_ids": [app_id]},
                },
                "provider": "OpenAI",
                "model_name": "gpt-4o-mini",
                "api_key": "test-key",
            },
        )
        assert started.status_code == 202
        turn_id = started.json()["turn_id"]

        # Stream SSE events and verify interrupt arrived
        stream = client.get(f"/api/v1/agent/turns/{turn_id}/events")
        assert stream.status_code == 200
        events = _parse_sse(stream.text)
        interrupt_event = next(e for e in events if e["type"] == "interrupt")
        workflow_id = interrupt_event["workflow_id"]
        interrupt_id = interrupt_event["interrupt_id"]
        assert interrupt_event["kind"] == "approval"

        # Replay with after=seq skips earlier events
        replayed = client.get(
            f"/api/v1/agent/turns/{turn_id}/events",
            params={"after": interrupt_event["seq"]},
        )
        replayed_events = _parse_sse(replayed.text)
        assert all(e["seq"] > interrupt_event["seq"] for e in replayed_events)

        # List active workflows
        wf_list = client.get(
            f"/api/v1/agent/sessions/{session_id}/workflows", params={"active": True}
        )
        assert wf_list.status_code == 200
        assert len(wf_list.json()) == 1
        assert wf_list.json()[0]["id"] == workflow_id

        # Resume via REST with stale interrupt_id -> 409
        stale = client.post(
            f"/api/v1/agent/workflows/{workflow_id}/resume",
            json={"interrupt_id": str(uuid4()), "value": {"approve_all": True}},
        )
        assert stale.status_code == 409

        # Resume via REST with valid interrupt_id -> 202 and completes
        resumed = client.post(
            f"/api/v1/agent/workflows/{workflow_id}/resume",
            json={"interrupt_id": interrupt_id, "value": {"approve_all": True}},
        )
        assert resumed.status_code == 202
        resume_turn_id = resumed.json()["turn_id"]
        resume_events = _parse_sse(client.get(f"/api/v1/agent/turns/{resume_turn_id}/events").text)
        assert any(e["type"] == "workflow" and e["status"] == "completed" for e in resume_events)

        # Messages endpoint returns persisted assistant message with action_result card
        msgs = client.get(f"/api/v1/agent/sessions/{session_id}/messages")
        assert msgs.status_code == 200
        assert any(
            any(c.get("kind") == "action_result" for c in m.get("cards", []))
            for m in msgs.json()
        )

        # Delete session cleans up cleanly
        deleted = client.delete(f"/api/v1/agent/sessions/{session_id}")
        assert deleted.status_code == 200 and deleted.json() == {"deleted": True}
