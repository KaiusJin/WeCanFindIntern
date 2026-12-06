"""Unit, workflow, and API tests for the Knowledge Wiki bounded context (P3)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime import llm as runtime_llm
from wecanfindintern.agent.runtime.checkpoint import CheckpointStore
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.driver import WorkflowDriver
from wecanfindintern.agent.runtime.manager import TurnManager
from wecanfindintern.agent.workflows import workflow_registry
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.knowledge.api import knowledge_router
from wecanfindintern.knowledge.domain.coverage import assess_coverage
from wecanfindintern.knowledge.domain.profile_sync import propose_profile_sync
from wecanfindintern.knowledge.domain.reconcile import materialize_skills, reconcile_claims
from wecanfindintern.knowledge.models import ClaimDraft
from wecanfindintern.knowledge.public import KnowledgeFacade
from wecanfindintern.llm.config import LlmConfig, LlmTiers
from wecanfindintern.platform.config import Settings
from wecanfindintern.profile.repository import ProfileRepository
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
    cfg = LlmConfig(provider="OpenAI", model_name="gpt-4o-mini", api_key="test-key")
    return LlmTiers(fast=cfg, deep=cfg)


# --------------------------------------------------------------------------- pure domain tests


def test_reconcile_supersedes_detects_conflict_and_materializes_skills() -> None:
    r1 = reconcile_claims(
        [],
        [
            ClaimDraft(
                kind="skill",
                subject_key="skill:py",
                statement="2 years of Python backend development",
                attributes={"display": "Python", "level": 2},
            ),
            ClaimDraft(
                kind="skill",
                subject_key="skill:postgres",
                statement="Used PostgreSQL in production",
                attributes={"display": "PostgreSQL", "level": 3},
            ),
        ],
        source_type="user_statement",
    )
    assert len(r1.new_claims) == 2
    assert r1.new_claims[0].subject_key == "skill:python"
    assert r1.new_claims[1].subject_key == "skill:postgresql"

    # Updating python with a different numeric claim supersedes and flags conflict
    r2 = reconcile_claims(
        r1.new_claims,
        [
            ClaimDraft(
                kind="skill",
                subject_key="skill:python3",
                statement="4 years of Python backend development",
                attributes={"display": "Python", "level": 3},
            )
        ],
        source_type="user_statement",
    )
    assert len(r2.superseded) == 1
    assert r2.superseded[0][0] == r1.new_claims[0].id
    assert len(r2.conflicts) == 1

    # Materialize skill graph
    active = [c for c in r1.new_claims if c.id != r2.superseded[0][0]] + r2.new_claims
    skills = materialize_skills(active)
    assert [s.skill_key for s in skills] == ["postgresql", "python"]
    assert all(s.level == 3 for s in skills)


def test_coverage_and_skip_cooldown_and_profile_sync() -> None:
    gaps = assess_coverage([])
    assert any(g.id == "overview:identity" for g in gaps)
    assert any(g.id == "goals:target" for g in gaps)

    # Skipping overview:identity suppresses it
    from datetime import UTC, datetime

    now_iso = datetime.now(UTC).isoformat()
    filtered = assess_coverage([], skipped_gaps={"overview:identity": now_iso})
    assert all(g.id != "overview:identity" for g in filtered)

    # Profile sync proposes only missing skills
    claims = reconcile_claims(
        [],
        [
            ClaimDraft(
                kind="skill",
                subject_key="skill:python",
                statement="Python",
                attributes={"display": "Python", "level": 3},
            ),
            ClaimDraft(
                kind="skill",
                subject_key="skill:rust",
                statement="Rust",
                attributes={"display": "Rust", "level": 2},
            ),
        ],
        source_type="user_statement",
    ).new_claims
    changes = propose_profile_sync(claims, {"skills": [{"category": "Lang", "items": ["Python"]}]})
    assert len(changes) == 1
    assert changes[0].field == "Rust"


# --------------------------------------------------------------------------- WikiBuild workflow


def test_wiki_build_workflow_incremental_ask_review_and_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_index = 0

    def fake_call(_config, system, _user, _timeout, _use_cache):
        nonlocal call_index
        call_index += 1
        if "extract structured factual claims" in system.lower():
            if call_index == 1:
                return SimpleNamespace(
                    data={
                        "claims": [
                            {
                                "kind": "skill",
                                "subject_key": "skill:python",
                                "statement": "Proficient in Python backend APIs",
                                "attributes": {"display": "Python", "level": 3},
                                "evidence": "I build Python backend APIs",
                                "confidence": 0.95,
                            }
                        ]
                    }
                )
            return SimpleNamespace(
                data={
                    "claims": [
                        {
                            "kind": "identity",
                            "subject_key": "identity:summary",
                            "statement": "3rd-year CS student at Waterloo",
                            "attributes": {},
                            "evidence": "3rd-year CS student at Waterloo",
                            "confidence": 0.95,
                        }
                    ]
                }
            )
        # draft_page
        return SimpleNamespace(
            data={
                "title": "Drafted Page",
                "body_md": "## Summary\n- Proficient in Python backend APIs",
                "claim_ids": [],
            }
        )

    monkeypatch.setattr(runtime_llm, "_call", fake_call)

    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        checkpoints = CheckpointStore(tmp_path / "wiki_ckpt.sqlite3")
        await checkpoints.open()
        try:
            facade = KnowledgeFacade(db.user)
            repo = AgentRepository(db.user)
            deps = AgentDeps(
                job_repo=JobReadRepository(db.catalog),
                tracker_repo=TrackerRepository(db.user),
                profile_repo=ProfileRepository(db.user),
                waterlooworks=None,
                llm=_fake_tiers(),
                services={"knowledge": facade},
            )
            driver = WorkflowDriver(workflow_registry(), checkpoints)
            manager = TurnManager(repo)
            session = await repo.create_session(title="Wiki build")

            # 1. Start incremental wiki_build -> asks identity question (importance 9)
            async def start_work(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.start(
                    ctx,
                    "wiki_build",
                    {"mode": "incremental", "user_text": "I build Python backend APIs."},
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "questions"

            t1 = await manager.start(session.id, "start", start_work)
            await manager.wait(t1.id)
            wf = await repo.waiting_workflow(session.id)
            assert wf is not None and wf.waiting is not None

            # 2. Answer question -> extracts identity -> drafts pages -> review approval interrupt
            async def answer_work(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx,
                    wf,
                    wf.waiting["interrupt_id"],
                    {
                        "answers": {"overview:identity": "3rd-year CS student at Waterloo"},
                        "skipped": [],
                    },
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "approval"

            t2 = await manager.start(session.id, "resume", answer_work)
            await manager.wait(t2.id)
            wf2 = await repo.waiting_workflow(session.id)
            assert wf2 is not None and wf2.waiting is not None

            # 3. Approve drafted pages -> commits claims, pages, skills, then proposes profile sync
            async def approve_work(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                await driver.resume(
                    ctx,
                    wf2,
                    wf2.waiting["interrupt_id"],
                    {"approve_all": True},
                    sink,
                )

            t3 = await manager.start(session.id, "resume", approve_work)
            await manager.wait(t3.id)

            pages = await facade.list_pages()
            skills = await facade.get_skill_graph()
            assert len(pages) >= 1
            assert any(s.skill_key == "python" and s.level == 3 for s in skills)
            summary = await facade.candidate_summary()
            assert "Python" in summary
        finally:
            await checkpoints.close()
            await db.close()

    asyncio.run(scenario())


# --------------------------------------------------------------------------- REST API tests


def test_knowledge_api_pages_versions_inbox_and_skills(tmp_path: Path) -> None:
    db = _make_db(tmp_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.open()
        app.state.database = db
        app.state.knowledge = KnowledgeFacade(db.user)
        yield
        await db.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(knowledge_router)

    with TestClient(app) as client:
        # 1. Create/edit page via PUT -> creates v1, then v2
        p1 = client.put(
            "/api/v1/knowledge/pages/overview",
            json={"title": "Overview", "body_md": "# Me\nCS student.", "change_note": "Initial"},
        )
        assert p1.status_code == 200
        assert p1.json()["version"] == 1

        p2 = client.put(
            "/api/v1/knowledge/pages/overview",
            json={
                "title": "Overview",
                "body_md": "# Me\nCS student at UW.",
                "change_note": "Add UW",
            },
        )
        assert p2.status_code == 200
        assert p2.json()["version"] == 2

        versions = client.get("/api/v1/knowledge/pages/overview/versions")
        assert versions.status_code == 200
        assert [v["version"] for v in versions.json()] == [2, 1]

        # 2. Seed a pending claim and approve it via inbox decision
        facade: KnowledgeFacade = app.state.knowledge
        created = asyncio.run(
            facade.add_claims(
                [
                    ClaimDraft(
                        kind="skill",
                        subject_key="skill:typescript",
                        statement="Built React apps with TypeScript",
                        attributes={"display": "TypeScript", "level": 2},
                    )
                ],
                source_type="inference",
            )
        )
        pending = client.get("/api/v1/knowledge/claims", params={"status": "pending"})
        assert pending.status_code == 200
        assert len(pending.json()) == 1
        claim_id = created[0].id

        decided = client.post(
            f"/api/v1/knowledge/claims/{claim_id}/decision",
            json={"decision": "approve"},
        )
        assert decided.status_code == 200
        assert decided.json()["status"] == "active"

        skills = client.get("/api/v1/knowledge/skills")
        assert skills.status_code == 200
        assert any(s["skill_key"] == "typescript" for s in skills.json())
