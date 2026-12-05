"""Unit coverage for recommendation document metadata and hybrid fusion."""

import asyncio
from uuid import uuid4

from wecanfindintern.catalog.features.recommend_jobs.documents import (
    DOCUMENT_VERSION,
    build_public_document,
    build_waterloo_document,
)
from wecanfindintern.catalog.features.recommend_jobs.indexer import RecommendationIndexer
from wecanfindintern.catalog.features.recommend_jobs.repository import (
    RecommendationFilters,
    _document_filter_sql,
    _ranked_ids_with_lexical_floor,
)
from wecanfindintern.waterlooworks.domain.boards import infer_waterloo_opportunity_type


def test_public_document_accepts_only_feed_fields_and_preserves_markdown():
    job_id = uuid4()
    description = "## Role\n\n- systems_v2\n  - Python\n\n| Skill |\n| --- |\n| SQL |"
    document = build_public_document(
        {
            "job_id": job_id,
            "title": "Developer Intern",
            "company_name": "Acme",
            "job_category": "software_engineering",
            "skill_tags": ["python", "sql"],
            "location_text": "Remote, CA",
            "work_mode": "remote",
            "description": description,
        }
    )

    assert document.source_job_id == document.public_job_id == str(job_id)
    assert document.normalized_skills == ["python", "sql"]
    assert document.requirement_tags == []
    assert "opportunity_type" not in document.metadata
    assert document.metadata["location"] == "Remote, CA"
    assert document.document_text.endswith(description)
    assert document.chunks


def test_waterloo_opportunity_type_is_indexed():
    assert infer_waterloo_opportunity_type(["full_cycle"]) == "co_op"
    assert infer_waterloo_opportunity_type(["graduating"]) == "new_grad"
    document = build_waterloo_document(
        {
            "source_job_id": "WW-1",
            "title": "Developer",
            "organization": "Acme",
            "boards": ["employer_student_direct"],
            "opportunity_type": "internship",
            "job_category": "software_engineering",
            "skill_tags": ["python", "excel"],
            "requirement_tags": ["bachelors"],
        }
    )
    assert DOCUMENT_VERSION == "recommend-document.v7"
    assert document.metadata["opportunity_type"] == "co_op"
    assert "Opportunity type: co_op" in document.document_text
    assert document.role_family == "software_engineering"
    assert document.normalized_skills == ["excel", "python"]
    assert document.requirement_tags == ["bachelors"]


def test_retrieval_filters_are_parameterized_and_cover_eligibility_fields():
    sql, parameters = _document_filter_sql(
        "d",
        RecommendationFilters(
            target_roles=("backend", "server engineer"),
            locations=("Toronto",),
            work_modes=("remote",),
            opportunity_types=("internship",),
        ),
    )
    assert "d.title" in sql
    assert "json_extract(d.metadata, '$.location')" in sql
    assert "json_extract(d.metadata, '$.work_mode')" in sql
    assert "json_extract(d.metadata, '$.opportunity_type')" in sql
    assert "Toronto" not in sql
    assert parameters == [
        "%backend%",
        "%server engineer%",
        "%toronto%",
        "remote",
        "internship",
    ]


def test_hybrid_fusion_reserves_lexical_candidates():
    lexical = [
        {"source_job_id": "exact-1"},
        {"source_job_id": "exact-2"},
        {"source_job_id": "exact-3"},
    ]
    fused = {
        "semantic-1": 1.0,
        "semantic-2": 0.9,
        "semantic-3": 0.8,
        "exact-1": 0.1,
        "exact-2": 0.09,
        "exact-3": 0.08,
    }
    ranked = _ranked_ids_with_lexical_floor(
        lexical=lexical,
        fused=fused,
        excluded=set(),
        limit=4,
    )
    assert ranked[:2] == ["exact-1", "exact-2"]
    assert ranked[2:] == ["semantic-1", "semantic-2"]


def test_hybrid_fusion_backfills_excluded_lexical_floor_entries():
    lexical = [
        {"source_job_id": "tracked"},
        {"source_job_id": "exact-1"},
        {"source_job_id": "exact-2"},
    ]
    fused = {"semantic": 1.0, "exact-1": 0.1, "exact-2": 0.09}
    ranked = _ranked_ids_with_lexical_floor(
        lexical=lexical,
        fused=fused,
        excluded={"tracked"},
        limit=4,
    )
    assert ranked[:2] == ["exact-1", "exact-2"]


def test_index_queue_excludes_rows_that_reached_retry_limit():
    executed = []

    class FakeConn:
        def execute(self, query, params):
            executed.append((query, params))
            return self

        def fetchall(self):
            return []

    class FakeStore:
        async def read(self, fn):
            return fn(FakeConn())

    report = asyncio.run(
        RecommendationIndexer(FakeStore()).index_pending(limit=20, max_attempts=3)
    )

    query, params = executed[0]
    assert "q.attempts < ?" in query
    assert params == (3, 20)
    assert report.scanned == 0
