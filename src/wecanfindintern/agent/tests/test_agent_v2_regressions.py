"""Regressions for the Agent v2 review: recall, gaps, learning, Tracker events."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from wecanfindintern.agent.conversation.actions import AnalyzeGapArgs, ScopedRecommendArgs
from wecanfindintern.agent.tests.test_agent_tools_recommend import (
    FakeWaterlooWorks,
    RecentJobRepo,
    make_deps,
    make_job,
    make_profile,
    run_recommend,
)
from wecanfindintern.agent.workflows.gap_plan import _parse_float, sample_role_jobs
from wecanfindintern.agent.workflows.plan_checkin import current_week
from wecanfindintern.agent.workflows.recall import normalize_candidate
from wecanfindintern.catalog.models import JobListFilters
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.domain.roles import resolve_role_family, role_search_query
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.domain.learner import LearnedFeedbackModel
from wecanfindintern.growth.domain.gaps import assess_gaps
from wecanfindintern.knowledge.domain.profile_skills import merge_profile_skills
from wecanfindintern.knowledge.models import KnowledgeSkill
from wecanfindintern.platform.config import Settings
from wecanfindintern.platform.events import event_bus
from wecanfindintern.recommendations.cache import recommendation_cache
from wecanfindintern.recommendations.scoped import SearchScope, rank_candidates_v5
from wecanfindintern.tracker.models import ApplicationStage, TrackerCreateRequest
from wecanfindintern.tracker.repository import TrackerRepository

WW_ITEM = {
    "source_job_id": "123456",
    "title": "Data Scientist Co-op",
    "organization": "Shopify",
    "location_text": "Toronto, ON",
    "work_mode": "hybrid",
    "skill_tags": ["Python", "SQL"],
}


def test_job_list_filters_has_no_search_field():
    # The bug: JobListFilters(search=...) was silently ignored.
    assert "search" not in JobListFilters.model_fields
    assert JobListFilters(query="data").query == "data"


def test_normalize_candidate_handles_waterlooworks_and_catalog_shapes():
    ww = normalize_candidate(WW_ITEM, "waterloo_work")
    assert ww["job_id"] == "123456"
    assert ww["company"] == "Shopify"
    public = normalize_candidate(
        {"id": "abc", "title": "x", "company_name": "Acme", "location": {"text": "Waterloo, ON"}},
        "public",
    )
    assert public["job_id"] == "abc" and public["location"] == "Waterloo, ON"


def test_features_read_organization_and_location_objects():
    feats = extract_job_features(WW_ITEM)
    assert feats.company == "shopify" and feats.location == "toronto, on"
    feats = extract_job_features(
        {"title": "Backend Intern", "location": {"text": "Toronto, ON", "region_code": "ON"}}
    )
    assert feats.location == "toronto, on" and feats.region == "on"


def test_scoped_ranker_keeps_waterlooworks_jobs():
    ranked = rank_candidates_v5(
        [normalize_candidate(WW_ITEM, "waterloo_work")],
        scope=SearchScope(role_families=["data"]),
        limit=5,
    )
    assert [item["job_id"] for item in ranked] == ["123456"]


def test_role_query_and_family_resolution():
    assert resolve_role_family("data scientist") == "data"
    assert resolve_role_family("ml") == "ml"
    assert '"data scientist"' in role_search_query(["data"])


class _RoleRepo:
    def __init__(self, jobs):
        self.jobs = jobs
        self.queries: list[str | None] = []

    async def list_jobs(self, filters):
        self.queries.append(filters.query)
        return SimpleNamespace(items=list(self.jobs))

    async def get_job(self, job_id):
        return next((job for job in self.jobs if job.id == job_id), None)


class _Job(SimpleNamespace):
    def model_dump(self, mode="python"):
        return {"id": str(self.id), "title": self.title, "company_name": "Acme"}


def test_sample_role_jobs_queries_by_role_and_keeps_the_family():
    jobs = [
        _Job(id=uuid4(), title=title)
        for title in (
            "Data Scientist Intern",
            "Data Analyst",
            "Analytics Engineer",
            "Frontend Developer",
        )
    ]
    repo = _RoleRepo(jobs)
    deps = SimpleNamespace(job_repo=repo, waterlooworks=None)
    sample = asyncio.run(sample_role_jobs(deps, "data scientist"))
    assert repo.queries[0] == "data scientist"
    assert {job["title"] for job in sample} == {
        "Data Scientist Intern",
        "Data Analyst",
        "Analytics Engineer",
    }


def test_readiness_is_zero_without_requirements_and_profile_skills_count():
    assert assess_gaps([], [])[1] == 0.0
    profile = make_profile("Python")
    merged = merge_profile_skills(
        [KnowledgeSkill(skill_key="react", display="React", level=3)], profile
    )
    by_key = {skill.skill_key: skill for skill in merged}
    assert by_key["react"].level == 3
    assert by_key["python"].level == 1 and by_key["python"].evidence_count == 0


def test_hours_parsing_and_current_week():
    assert [_parse_float(x, 6, 1, 40) for x in ("10h", "十二小时", "两", "", "abc")] == [
        10.0,
        12.0,
        2.0,
        6,
        6,
    ]
    assert current_week("2026-12-01", today=date(2026, 12, 15)) == 3
    assert current_week("2026-12-20", today=date(2026, 12, 15)) == 1


def test_action_arguments_are_validated():
    with pytest.raises(ValueError):
        AnalyzeGapArgs()
    args = AnalyzeGapArgs(job_refs=[{"job_id": "1", "source": "waterloo_work"}])
    assert args.job_refs[0].source == "waterloo_work"
    assert ScopedRecommendArgs(message_scope={"work_modes": ["remote"]}).message_scope.work_modes


class _Knowledge:
    async def get_skill_graph(self):
        return [KnowledgeSkill(skill_key="fastapi", display="FastAPI", level=2)]


class _Feedback:
    def __init__(self, model):
        self.model = model
        self.repo = SimpleNamespace(record_recommendation_request=self._record)

    async def recompute_model(self):
        return self.model

    async def _record(self, **_kwargs):
        return "request-1"


@pytest.fixture
def _clean_cache():
    recommendation_cache.clear()
    yield
    recommendation_cache.clear()


def test_recommendations_use_wiki_skills_and_feedback(_clean_cache):
    liked = make_job(title="Backend Intern", company="Acme", skills=("fastapi",))
    banned = make_job(title="Backend Intern", company="Evil Corp", skills=("fastapi",))
    deps = make_deps(
        job_repo=RecentJobRepo([liked, banned]),
        profile=SimpleNamespace(get_profile=_async(make_profile())),
        ww=FakeWaterlooWorks([]),
    )
    model = LearnedFeedbackModel(
        affinities={"company": {"acme": 1.0}},
        banned={("company", "evil corp")},
        event_count=4,
    )
    deps.services = {"knowledge": _Knowledge(), "feedback": _Feedback(model)}
    result = run_recommend(deps)
    recommendations = result["data"]["recommendations"]
    assert [rec["company"] for rec in recommendations] == ["Acme"]
    assert "fastapi" in recommendations[0]["matched_skills"]
    assert "Matches your interest in acme" in recommendations[0]["reasons"]
    assert result["data"]["request_id"] == "request-1"


def _async(value):
    async def call():
        return value

    return call


def test_bulk_tracker_changes_publish_events(tmp_path: Path):
    seen: list[tuple[str, str]] = []

    async def scenario():
        db = Database(
            Settings(
                user_db_path=tmp_path / "user.sqlite3",
                catalog_db_path=tmp_path / "catalog.sqlite3",
                schema_dir=DEFAULT_SCHEMA_DIR,
            )
        )
        await db.open()
        event_bus.clear()
        event_bus.subscribe(
            "tracker.stage_changed", lambda e: seen.append((e.type, e.payload["stage"]))
        )
        event_bus.subscribe(
            "tracker.application_deleted", lambda e: seen.append((e.type, e.payload["title"]))
        )
        try:
            repo = TrackerRepository(db.user)
            app = await repo.create_application(
                TrackerCreateRequest(company_name="Acme", title="Backend Intern")
            )
            await repo.bulk_update([app.id], stage=ApplicationStage.APPLIED)
            await repo.bulk_delete([app.id])
            await asyncio.sleep(0.05)
        finally:
            event_bus.clear()
            await db.close()

    asyncio.run(scenario())
    assert seen == [
        ("tracker.stage_changed", "applied"),
        ("tracker.application_deleted", "Backend Intern"),
    ]


def test_named_companies_route_without_the_model() -> None:
    from wecanfindintern.agent.conversation.router import route_named_jobs

    known = [
        {
            "source": "public",
            "job_id": "lyft-1",
            "title": "Software Engineer Intern, Backend",
            "company": "Lyft",
        },
        {
            "source": "public",
            "job_id": "eq-1",
            "title": "Intern - Software Engineer",
            "company": "EQ Bank",
        },
        {
            "source": "public",
            "job_id": "bree-p",
            "title": "Software Engineer, Product (Co-op)",
            "company": "Bree",
        },
        {
            "source": "public",
            "job_id": "bree-b",
            "title": "Software Engineer, Backend (Co-op)",
            "company": "Bree",
        },
    ]
    plan = route_named_jobs("深度分析一下 Bree 那个 backend Co-op 适不适合我", known)
    assert plan is not None
    assert plan.steps[0].action == "analyse_job"
    assert plan.steps[0].arguments["job"]["job_id"] == "bree-b"

    plan = route_named_jobs("对比一下 EQ Bank 和 Lyft", known)
    assert plan is not None and plan.steps[0].action == "compare_jobs"
    assert [ref["job_id"] for ref in plan.steps[0].arguments["jobs"]] == ["eq-1", "lyft-1"]

    assert route_named_jobs("帮我找 Lyft 的其他岗位", known) is None


def test_search_results_drop_duplicate_postings() -> None:
    from wecanfindintern.agent.job_access import dedupe_jobs

    jobs = [
        {
            "job_id": "1",
            "title": "SWE Intern, Backend",
            "company": "Lyft",
            "location": "Toronto, Ontario, Canada",
        },
        {
            "job_id": "2",
            "title": "SWE Intern, Backend",
            "company": "Lyft",
            "location": "Toronto, ON, CA",
        },
        {
            "job_id": "3",
            "title": "SWE Intern, Backend",
            "company": "Lyft",
            "location": "Vancouver, BC",
        },
    ]
    assert [job["job_id"] for job in dedupe_jobs(jobs)] == ["1", "3"]


def test_agent_cannot_filter_by_opportunity_type():
    from wecanfindintern.agent.models import RecommendJobsArgs, SearchJobsArgs
    from wecanfindintern.recommendations.scoped import SearchScope

    # Every catalog job is a co-op / full-time role; there is no type to filter on.
    for model in (SearchJobsArgs, RecommendJobsArgs, SearchScope):
        assert "opportunity_types" not in model.model_fields


def test_write_replies_are_localized_and_readable():
    from wecanfindintern.agent.presenter.replies import format_execution_reply

    stage = {
        "data": {
            "stage": "applied",
            "results": [{"company": "Lyft", "title": "SWE Intern", "status": "updated"}],
        }
    }
    assert format_execution_reply("update_tracker_stage", stage, "zh") == (
        "- Lyft — SWE Intern：已移到「已投递」"
    )
    profile = {
        "data": {
            "changes": [{"section": "skills", "field": "skills", "old": ["11"], "new": ["Python"]}]
        }
    }
    assert "Skills: 11 → Python" in format_execution_reply("update_profile", profile, "en")


def test_analysis_report_folds_unknown_requirements():
    from wecanfindintern.agent.presenter.job_reports import analysis_reply

    unknown = {"requirement": "Knows Go", "jd_evidence": "Go", "profile_match": "unknown"}
    analysis = {
        "title": "SWE",
        "company": "Acme",
        "recommendation": "consider",
        "must_have_requirements": [unknown] * 5,
        "preferred_requirements": [
            {"requirement": "Python", "profile_match": "matched", "rationale": "Listed skill"}
        ],
        "risks": {"location": {"status": "unknown"}, "deadline": {"status": "clear"}},
        "unknowns": [f"item {i}" for i in range(9)],
    }
    text = analysis_reply([{"data": {"analysis": analysis}}], "analyse Acme")
    assert "**Python** (nice to have · matched): Listed skill" in text
    assert "5 requirement(s) have no evidence" in text
    assert "JD evidence" not in text
    assert "Could not confirm: Location / work mode" in text
    assert "4 more" in text


def test_letterless_skills_do_not_match_numbers_in_titles():
    from wecanfindintern.recommendations.scoring import expand_skill_terms

    assert expand_skill_terms({"33", "11", "C++", "Python"}) == {"c++", "python"} | (
        expand_skill_terms({"C++", "Python"}) - {"c++", "python"}
    )
    assert not expand_skill_terms({"33"})


def test_scoped_work_mode_keeps_postings_without_a_mode():
    from wecanfindintern.recommendations.scoped import SearchScope, matches_hard_scope

    scope = SearchScope(work_modes=["remote"])
    assert matches_hard_scope({"title": "SWE Intern", "work_mode": "unknown"}, scope)
    assert matches_hard_scope({"title": "SWE Intern"}, scope)
    assert not matches_hard_scope({"title": "SWE Intern", "work_mode": "onsite"}, scope)
