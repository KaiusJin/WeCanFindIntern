"""Unit, workflow, and API tests for the Growth bounded context (P4)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, timedelta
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
from wecanfindintern.growth.api import growth_router
from wecanfindintern.growth.domain.gaps import assess_gaps
from wecanfindintern.growth.domain.matrix import (
    build_requirement_matrix,
    fallback_requirements_from_job,
)
from wecanfindintern.growth.domain.planner import (
    select_today_tasks,
    trim_plan_tasks,
    validate_plan_tasks,
)
from wecanfindintern.growth.models import PlanTask, PlanTaskDraft, RequirementItem
from wecanfindintern.growth.public import GrowthFacade
from wecanfindintern.knowledge.models import KnowledgeSkill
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


def test_matrix_and_gap_readiness_and_evidence_cap() -> None:
    reqs_job1 = [
        RequirementItem(skill_key="py", display="Python", must=True),
        RequirementItem(skill_key="k8s", display="Kubernetes", must=True),
    ]
    reqs_job2 = [
        RequirementItem(skill_key="python3", display="Python", must=True),
        RequirementItem(skill_key="docker", display="Docker", must=False),
    ]
    matrix = build_requirement_matrix([reqs_job1, reqs_job2])
    by_key = {r.skill_key: r for r in matrix}
    assert by_key["python"].frequency == 2
    assert by_key["python"].weight == 1.5
    assert by_key["kubernetes"].weight == 0.75
    assert by_key["docker"].weight == 0.5

    # Candidate knows Python L3 with evidence, Kubernetes L3 with NO evidence (capped at 1)
    skills = [
        KnowledgeSkill(skill_key="python", display="Python", level=3, evidence_count=2),
        KnowledgeSkill(skill_key="kubernetes", display="Kubernetes", level=3, evidence_count=0),
    ]
    gaps, readiness = assess_gaps(matrix, skills)
    g_by_key = {g.skill_key: g for g in gaps}
    assert g_by_key["python"].gap == 0
    assert g_by_key["kubernetes"].current_level == 1
    assert g_by_key["kubernetes"].gap == 1
    assert g_by_key["docker"].gap == 1
    assert 0.0 < readiness < 100.0

    # Fallback extraction from skill_tags
    fb = fallback_requirements_from_job({"skill_tags": ["React.js", "TS"]})
    assert [r.skill_key for r in fb] == ["react", "typescript"]


def test_alternative_requirements_accept_any_listed_skill() -> None:
    matrix = build_requirement_matrix(
        [
            [
                RequirementItem(
                    skill_key="programming languages",
                    display=(
                        "Experience coding in Java, C++, Python, JavaScript, or similar languages"
                    ),
                    must=True,
                ),
                RequirementItem(skill_key="java and go", display="Java and Go", must=True),
            ]
        ]
    )
    skills = [KnowledgeSkill(skill_key="python", display="Python", level=2, evidence_count=1)]
    gaps, _ = assess_gaps(matrix, skills)
    by_key = {g.skill_key: g for g in gaps}
    assert by_key["programming languages"].current_level == 2
    assert by_key["programming languages"].gap == 0
    # Without an alternatives marker, naming other skills does not count.
    assert by_key["java and go"].current_level == 0


def test_plan_validation_trim_and_daily_selection() -> None:
    matrix = build_requirement_matrix(
        [[RequirementItem(skill_key="kubernetes", display="Kubernetes", must=True)]]
    )
    gaps, _ = assess_gaps(matrix, [])
    bad_tasks = [
        PlanTaskDraft(
            gap_keys=[],
            week_index=1,
            due_date="2027-01-01",
            title="Over budget",
            est_hours=10.0,
        )
    ]
    errors = validate_plan_tasks(
        bad_tasks, gaps, hours_per_week=6.0, start_date="2026-12-01", end_date="2026-12-28"
    )
    assert len(errors) == 3  # date out of range, over budget, missing top gap

    trimmed = trim_plan_tasks(
        [
            PlanTaskDraft(gap_keys=["kubernetes"], week_index=1, title="A", est_hours=4.0),
            PlanTaskDraft(gap_keys=["kubernetes"], week_index=1, title="B", est_hours=4.0),
        ],
        hours_per_week=6.0,
        start_date="2026-12-01",
        end_date="2026-12-28",
    )
    assert [t.title for t in trimmed] == ["A"]

    today = date(2026, 12, 10)
    tasks = [
        PlanTask(
            id="1", plan_id="p", week_index=1, due_date="2026-12-09", title="Overdue", status="todo"
        ),
        PlanTask(
            id="2", plan_id="p", week_index=1, due_date="2026-12-10", title="Today", status="todo"
        ),
        PlanTask(
            id="3", plan_id="p", week_index=1, due_date="2026-12-10", title="Done", status="done"
        ),
        PlanTask(
            id="4", plan_id="p", week_index=3, due_date="2026-12-25", title="Future", status="todo"
        ),
    ]
    selected = select_today_tasks(tasks, today=today, current_week=1, limit=5)
    assert [t.id for t in selected] == ["1", "2"]


# --------------------------------------------------------------------------- Workflows


def test_gap_plan_and_checkin_workflows_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = date.today().isoformat()
    due = (date.today() + timedelta(days=5)).isoformat()

    def fake_call(_config, system, _user, _timeout, _use_cache):
        low = system.lower()
        if "extract structured skill" in low:
            return SimpleNamespace(
                data={
                    "requirements": [
                        {
                            "skill_key": "kubernetes",
                            "display": "Kubernetes",
                            "kind": "hard_skill",
                            "must": True,
                            "evidence": "Deploy services on Kubernetes",
                        }
                    ]
                }
            )
        if "grounded explanations" in low:
            return SimpleNamespace(
                data={
                    "explanations": [
                        {
                            "skill_key": "kubernetes",
                            "why_important": "Core deployment platform for this team.",
                            "transferable_claim_ids": [],
                        }
                    ]
                }
            )
        # generate_plan or replan
        return SimpleNamespace(
            data={
                "title": "Kubernetes Readiness Plan",
                "tasks": [
                    {
                        "gap_keys": ["kubernetes"],
                        "week_index": 1,
                        "due_date": due,
                        "title": "Deploy sample API on local k8s",
                        "detail": "Build Deployment + Service manifests",
                        "deliverable": "Working manifest repo",
                        "est_hours": 4.0,
                    }
                ],
            }
        )

    monkeypatch.setattr(runtime_llm, "_call", fake_call)

    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        checkpoints = CheckpointStore(tmp_path / "growth_ckpt.sqlite3")
        await checkpoints.open()
        try:
            knowledge = KnowledgeFacade(db.user)
            growth = GrowthFacade(db.user, knowledge=knowledge)
            repo = AgentRepository(db.user)
            deps = AgentDeps(
                job_repo=JobReadRepository(db.catalog),
                tracker_repo=TrackerRepository(db.user),
                profile_repo=ProfileRepository(db.user),
                waterlooworks=None,
                llm=_fake_tiers(),
                services={"knowledge": knowledge, "growth": growth},
            )
            driver = WorkflowDriver(workflow_registry(), checkpoints)
            manager = TurnManager(repo)
            session = await repo.create_session(title="Gap & Plan")

            # 1. Start gap_plan with inline job ref -> pauses at plan_constraints
            async def start_gap(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.start(
                    ctx,
                    "gap_plan",
                    {
                        "job_refs": [
                            {
                                "job_id": "inline-1",
                                "source": "public",
                                "title": "Infra Intern",
                                "company": "CloudCo",
                                "jd": "Must know Kubernetes deployments.",
                            }
                        ]
                    },
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "questions"

            t1 = await manager.start(session.id, "start", start_gap)
            await manager.wait(t1.id)
            wf = await repo.waiting_workflow(session.id)
            assert wf is not None and wf.waiting is not None

            # 2. Answer constraints -> generates plan -> pauses at review_plan
            async def answer_constraints(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx,
                    wf,
                    wf.waiting["interrupt_id"],
                    {"answers": {"hours_per_week": "6", "weeks": "2"}, "skipped": ["focus"]},
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "approval"

            t2 = await manager.start(session.id, "resume", answer_constraints)
            await manager.wait(t2.id)
            wf2 = await repo.waiting_workflow(session.id)
            assert wf2 is not None and wf2.waiting is not None

            # 3. Approve plan -> commits gap report and growth plan
            async def approve_plan(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx, wf2, wf2.waiting["interrupt_id"], {"approve_all": True}, sink
                )
                assert outcome.status == "completed"

            t3 = await manager.start(session.id, "resume", approve_plan)
            await manager.wait(t3.id)

            plans = await growth.list_plans()
            assert len(plans) == 1
            plan_id = plans[0].id
            assert plans[0].start_date == start

            # 4. Run plan_checkin -> ask_reflection -> ingest_and_replan -> review -> commit
            async def start_checkin(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.start(
                    ctx, "plan_checkin", {"plan_id": plan_id, "week_index": 1}, sink
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "questions"

            t4 = await manager.start(session.id, "start", start_checkin)
            await manager.wait(t4.id)
            cwf = await repo.waiting_workflow(session.id)
            assert cwf is not None and cwf.waiting is not None

            async def answer_reflection(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx,
                    cwf,
                    cwf.waiting["interrupt_id"],
                    {
                        "answers": {
                            "blockers": "Helm charts took longer",
                            "learned": "Built working k8s deployment manifests",
                        },
                        "skipped": [],
                    },
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "approval"

            t5 = await manager.start(session.id, "resume", answer_reflection)
            await manager.wait(t5.id)
            cwf2 = await repo.waiting_workflow(session.id)
            assert cwf2 is not None and cwf2.waiting is not None

            async def approve_checkin(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx, cwf2, cwf2.waiting["interrupt_id"], {"approve_all": True}, sink
                )
                assert outcome.status == "completed"

            t6 = await manager.start(session.id, "resume", approve_checkin)
            await manager.wait(t6.id)

            # Check reflection created a pending Knowledge Wiki claim
            pending = await knowledge.list_claims(status="pending")
            assert len(pending) >= 1
            checkins = await growth.list_checkins(plan_id=plan_id)
            assert len(checkins) == 1 and checkins[0].status == "done"
        finally:
            await checkpoints.close()
            await db.close()

    asyncio.run(scenario())


# --------------------------------------------------------------------------- REST API tests


def test_growth_api_today_patch_task_creates_wiki_claim(tmp_path: Path) -> None:
    db = _make_db(tmp_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.open()
        app.state.database = db
        app.state.knowledge = KnowledgeFacade(db.user)
        app.state.growth = GrowthFacade(db.user, knowledge=app.state.knowledge)
        yield
        await db.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(growth_router)

    with TestClient(app) as client:
        growth: GrowthFacade = app.state.growth
        knowledge: KnowledgeFacade = app.state.knowledge
        today_str = date.today().isoformat()
        end_str = (date.today() + timedelta(weeks=2)).isoformat()
        plan = asyncio.run(
            growth.repo.save_plan(
                gap_report_id=None,
                title="Backend Prep",
                hours_per_week=6.0,
                start_date=today_str,
                end_date=end_str,
                tasks=[
                    PlanTaskDraft(
                        gap_keys=["postgresql"],
                        week_index=1,
                        due_date=today_str,
                        title="Optimize slow SQL queries",
                        est_hours=2.0,
                    )
                ],
            )
        )
        task_id = plan.tasks[0].id

        today_res = client.get("/api/v1/growth/today")
        assert today_res.status_code == 200
        assert len(today_res.json()["tasks"]) == 1

        patch_res = client.patch(
            f"/api/v1/growth/tasks/{task_id}",
            json={"status": "done", "note": "Added composite indexes and cut latency by 40%"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["status"] == "done"

        pending = asyncio.run(knowledge.list_claims(status="pending"))
        assert len(pending) == 1
        assert pending[0].source_type == "plan_task"
        assert pending[0].subject_key == "skill:postgresql"
