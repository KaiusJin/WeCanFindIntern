"""Unit tests for AI Agent contracts and fast routing rules."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from wecanfindintern.agent.conversation.router import fast_route
from wecanfindintern.agent.models import (
    AddIntoTrackerArgs,
    AgentContext,
    AgentJobContext,
    AgentMessage,
    AgentSession,
    AnalyseJobArgs,
    CompareJobsArgs,
    JobReference,
    RecommendJobsArgs,
    RemoveTrackerArgs,
    SearchJobsArgs,
    UpdateTrackerStageArgs,
)
from wecanfindintern.tracker.models import ApplicationStage


def test_agent_session_and_message_models():
    session = AgentSession(
        id=uuid4(),
        title="Hello",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    message = AgentMessage(
        id=uuid4(),
        session_id=session.id,
        role="user",
        content="hi",
        created_at=datetime.now(UTC),
    )
    assert session.title == "Hello"
    assert message.role == "user"


def test_job_reference_display():
    ref = JobReference(job_id=" abc-123 ", source="waterloo_work")
    assert ref.job_id == "abc-123"
    assert ref.display() == "ww:abc-123"
    assert JobReference(job_id="x").display() == "public:x"


def test_analyse_job_accepts_exactly_one_job_reference():
    ref = JobReference(job_id="job-1", source="public")
    assert AnalyseJobArgs(job=ref).job == ref
    assert AnalyseJobArgs(job=ref, response_language="zh").response_language == "zh"


def test_tool_argument_models_validate():
    search = SearchJobsArgs(query="python", source="waterloo_work", limit=5)
    assert search.source == "waterloo_work"

    add = AddIntoTrackerArgs(jobs=[JobReference(job_id="j1", source="public")])
    assert add.jobs[0].display() == "public:j1"

    stage = UpdateTrackerStageArgs(
        application_ids=[str(uuid4())],
        stage=ApplicationStage.INTERVIEW,
    )
    assert stage.stage == ApplicationStage.INTERVIEW

    removal = RemoveTrackerArgs(application_ids=[str(uuid4())])
    assert removal.application_ids


def test_agent_context_accepts_one_to_five_jobs():
    jobs = [
        AgentJobContext(id=f"job-{index}", source="public", title=f"Role {index}")
        for index in range(5)
    ]
    assert len(AgentContext(jobs=jobs).jobs) == 5

    with pytest.raises(ValueError):
        AgentContext(jobs=[])
    with pytest.raises(ValueError):
        AgentContext(jobs=[*jobs, AgentJobContext(id="job-5")])


def test_compare_jobs_requires_two_to_five_references():
    refs = [JobReference(job_id=f"job-{index}") for index in range(5)]
    assert len(CompareJobsArgs(jobs=refs).jobs) == 5
    with pytest.raises(ValueError):
        CompareJobsArgs(jobs=refs[:1])
    with pytest.raises(ValueError):
        CompareJobsArgs(jobs=[*refs, JobReference(job_id="job-5")])


def test_search_jobs_supports_ranking_filters_and_pagination():
    search = SearchJobsArgs(
        query="backend intern",
        work_modes=["remote", "hybrid"],
        opportunity_types=["internship"],
        recruiting_terms=["Fall 2026"],
        posted_after="2026-08-01",
        public_cursor="public-cursor",
        waterloo_cursor="waterloo-cursor",
        limit=50,
    )
    assert search.posted_after.isoformat() == "2026-08-01"
    assert search.public_cursor == "public-cursor"
    assert search.waterloo_cursor == "waterloo-cursor"
    assert search.limit == 50


def test_recommend_jobs_uses_low_latency_ranking_by_default():
    assert RecommendJobsArgs().use_semantic_retrieval is True
    assert RecommendJobsArgs().use_llm_rerank is False


def test_fast_route_answers_waiting_approval():
    waiting = {"kind": "approval", "interrupt_id": "i1", "payload": {}}
    assert fast_route("yes", [], waiting).workflow_action == "answer"
    assert fast_route("确认", [], waiting).workflow_action == "answer"
    assert fast_route("go ahead", [], waiting).workflow_action == "answer"
    assert fast_route("no", [], waiting).workflow_action == "cancel"
    assert fast_route("取消", [], waiting).workflow_action == "cancel"
    assert fast_route("not now", [], waiting).workflow_action == "cancel"
    assert fast_route("show me my interested jobs", [], waiting) is None


def test_fast_route_uses_attached_jobs():
    attached = [{"id": "a", "source": "public"}, {"id": "b", "source": "waterloo_work"}]
    compare = fast_route("compare these jobs", attached, None)
    assert compare.steps[0].action == "compare_jobs"
    assert compare.steps[0].arguments["jobs"][1] == {"source": "waterloo_work", "job_id": "b"}
    analyse = fast_route("分析一下这些岗位", attached, None)
    assert [step.action for step in analyse.steps] == ["analyse_job", "analyse_job"]
    add = fast_route("add them to my tracker as interested", attached, None)
    assert add.steps[0].action == "add_to_tracker"
    assert fast_route("hello", attached, None) is None
    assert fast_route("compare", [], None) is None
