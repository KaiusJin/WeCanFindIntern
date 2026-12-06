"""Unit and workflow tests for P5: feedback learning, Ranker v5, and ScopedRecommend."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime.checkpoint import CheckpointStore
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.driver import WorkflowDriver
from wecanfindintern.agent.runtime.manager import TurnManager
from wecanfindintern.agent.workflows import workflow_registry
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.feedback.domain.learner import (
    compute_affinities_and_competitiveness,
    rocchio_adjust,
)
from wecanfindintern.feedback.models import (
    CareerPreferenceItem,
    FeedbackOverride,
    InteractionEventRecord,
)
from wecanfindintern.feedback.public import FeedbackFacade
from wecanfindintern.knowledge.models import KnowledgeSkill
from wecanfindintern.platform.config import Settings
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.recommendations.scoped import (
    SearchScope,
    matches_hard_scope,
    merge_scopes,
    rank_candidates_v5,
)
from wecanfindintern.tracker.repository import TrackerRepository


def _ev(
    etype: str,
    job_id: str,
    *,
    company: str = "acme",
    role_family: str = "backend",
    location: str = "toronto, on",
    reason: str | None = None,
    age_days: int = 0,
) -> InteractionEventRecord:
    return InteractionEventRecord(
        id=f"e-{etype}-{job_id}-{age_days}",
        occurred_at=datetime.now(UTC) - timedelta(days=age_days),
        event_type=etype,  # type: ignore[arg-type]
        job_source="public",
        job_id=job_id,
        surface="jobs_board",
        reason=reason,
        features={
            "company": company,
            "role_family": role_family,
            "seniority": "intern",
            "location": location,
            "region": "on",
            "work_mode": "hybrid",
            "skills": ["python", "postgresql"],
        },
    )


def test_affinity_reason_scoping_overrides_competitiveness_and_rocchio() -> None:
    events = [
        _ev("apply", "1", company="shopify", role_family="backend", age_days=25),
        _ev("apply", "2", company="shopify", role_family="backend", age_days=25),
        _ev("apply", "3", company="shopify", role_family="backend", age_days=25),
        _ev("apply", "4", company="shopify", role_family="backend", age_days=25),
        _ev("apply", "5", company="shopify", role_family="backend", age_days=25),
        _ev("interview", "1", company="shopify", role_family="backend", age_days=10),
        _ev("dismiss", "9", company="badco", role_family="backend", reason="company"),
    ]
    overrides = [
        FeedbackOverride(feature="company", value="pinnedco", action="pin"),
        FeedbackOverride(feature="company", value="bannedco", action="ban"),
    ]
    model = compute_affinities_and_competitiveness(events, overrides=overrides)

    assert model.affinities["company"]["shopify"] > 0.4
    # Reason=company dismiss only penalized badco, not role_family=backend
    assert model.affinities["company"]["badco"] < 0.0
    assert model.affinities["role_family"]["backend"] > 0.3
    assert model.affinities["company"]["pinnedco"] == 1.0
    assert ("company", "bannedco") in model.banned

    # Competitiveness: 1 interview / 5 applies -> (1+1)/(5+4) = 2/9 ≈ 0.2222
    assert model.competitiveness["backend"]["applies"] == 5.0
    assert abs(model.competitiveness["backend"]["interview_rate"] - (2.0 / 9.0)) < 0.001

    # Rocchio adjusts query vector when >= 3 positive samples
    q = [1.0, 0.0, 0.0]
    pos = [([0.0, 1.0, 0.0], 1.0)] * 3
    adjusted = rocchio_adjust(q, pos_vectors=pos)
    assert adjusted[1] > 0.2
    # Below min_pos=3 returns unchanged
    assert rocchio_adjust(q, pos_vectors=pos[:2]) == q


def test_hard_scope_never_violated_and_ranker_v5_responds_to_feedback() -> None:
    hard_prefs = [
        CareerPreferenceItem(key="locations", value=["Toronto"], hard=True),
        CareerPreferenceItem(key="excluded_companies", value=["NoThanksCo"], hard=True),
    ]
    scope = merge_scopes(
        message_scope=SearchScope(role_families=["backend", "ml"]),
        preferences=hard_prefs,
    )
    assert scope.locations == ["toronto"]
    assert "nothanksco" in scope.excluded_companies

    candidates = [
        {
            "job_id": "j-out-loc",
            "source": "public",
            "title": "Backend Intern",
            "company_name": "Shopify",
            "location_text": "Vancouver, BC",
            "skill_tags": ["Python"],
        },
        {
            "job_id": "j-banned",
            "source": "public",
            "title": "Backend Intern",
            "company_name": "NoThanksCo",
            "location_text": "Toronto, ON",
            "skill_tags": ["Python"],
        },
        {
            "job_id": "j-pref",
            "source": "public",
            "title": "Backend Intern",
            "company_name": "FavCo",
            "location_text": "Toronto, ON",
            "skill_tags": ["Python"],
        },
        {
            "job_id": "j-other",
            "source": "public",
            "title": "Backend Intern",
            "company_name": "OtherCo",
            "location_text": "Toronto, ON",
            "skill_tags": ["Python"],
        },
        {
            "job_id": "j-ml",
            "source": "public",
            "title": "ML Engineer Intern",
            "company_name": "AICo",
            "location_text": "Toronto, ON",
            "skill_tags": ["Python"],
        },
    ]

    assert not matches_hard_scope(candidates[0], scope)
    assert not matches_hard_scope(candidates[1], scope)

    # Train positive affinity for FavCo
    events = [_ev("apply", f"p{i}", company="favco") for i in range(4)]
    model = compute_affinities_and_competitiveness(events)
    skills = [KnowledgeSkill(skill_key="python", display="Python", level=3, evidence_count=2)]

    ranked = rank_candidates_v5(
        candidates, scope=scope, skill_graph=skills, feedback_model=model, limit=5
    )
    ids = [r["job_id"] for r in ranked]
    assert "j-out-loc" not in ids
    assert "j-banned" not in ids
    assert ids[0] == "j-pref"
    assert any(r["exploration"] for r in ranked)


def test_scoped_recommend_workflow_multi_round_feedback(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(
            Settings(
                user_db_path=tmp_path / "user.sqlite3",
                catalog_db_path=tmp_path / "catalog.sqlite3",
                schema_dir=DEFAULT_SCHEMA_DIR,
            )
        )
        await db.open()
        checkpoints = CheckpointStore(tmp_path / "rec_ckpt.sqlite3")
        await checkpoints.open()
        try:
            # Seed 3 in-scope public jobs
            from tests.integration.conftest import seed_job

            j1 = seed_job(db, title="Backend Intern", company="Alpha", location_text="Toronto, ON")
            j2 = seed_job(db, title="Backend Intern", company="Beta", location_text="Toronto, ON")
            j3 = seed_job(db, title="Backend Intern", company="Gamma", location_text="Toronto, ON")
            assert j1 and j2 and j3

            feedback = FeedbackFacade(db.user)
            repo = AgentRepository(db.user)
            deps = AgentDeps(
                job_repo=JobReadRepository(db.catalog),
                tracker_repo=TrackerRepository(db.user),
                profile_repo=ProfileRepository(db.user),
                waterlooworks=None,
                services={"feedback": feedback},
            )
            driver = WorkflowDriver(workflow_registry(), checkpoints)
            manager = TurnManager(repo)
            session = await repo.create_session(title="Scoped Recommend")

            # Round 1: limit=2 -> returns 2 jobs and pauses on feedback interrupt
            async def start_rec(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.start(
                    ctx,
                    "scoped_recommend",
                    {"message_scope": {"locations": ["Toronto"]}, "limit": 2},
                    sink,
                )
                assert outcome.status == "waiting"
                assert outcome.interrupt is not None
                assert outcome.interrupt["kind"] == "feedback"

            t1 = await manager.start(session.id, "start", start_rec)
            await manager.wait(t1.id)
            wf = await repo.waiting_workflow(session.id)
            assert wf is not None and wf.waiting is not None
            first_items = wf.waiting["payload"]["items"]
            assert len(first_items) == 2

            # Round 2: send less_like(company) -> returns remaining unseen job
            async def send_fb(sink):
                ctx = RunContext(deps=deps, repo=repo, session_id=session.id)
                outcome = await driver.resume(
                    ctx,
                    wf,
                    wf.waiting["interrupt_id"],
                    {
                        "more_like": [],
                        "less_like": [{"id": first_items[0]["job_id"], "reason": "company"}],
                        "done": False,
                    },
                    sink,
                )
                assert outcome.status == "waiting"

            t2 = await manager.start(session.id, "resume", send_fb)
            await manager.wait(t2.id)

            # Verify less_like event was persisted
            recorded = await feedback.list_events(event_types=["less_like"])
            assert len(recorded) == 1
        finally:
            await checkpoints.close()
            await db.close()

    asyncio.run(scenario())
