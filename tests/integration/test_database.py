"""Repository-level integration tests against a live PostgreSQL database."""

from __future__ import annotations

import pytest

from tests.integration.conftest import seed_job
from wecanfindintern.agent.recommend.embeddings import EmbeddingConfig
from wecanfindintern.agent.recommend.repository import RecommendationRepository
from wecanfindintern.api.models import JobListFilters

pytestmark = pytest.mark.db


def test_geo_distribution_counts_by_region(database, run):
    seed_job(region_code="ON", country="CA")
    seed_job(region_code="ON", country="CA", title="Second Role")
    seed_job(region_code="NY", country="US", title="New York Role")

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    regions = run(repo.geo_distribution())

    by_code = {item["region_code"]: item for item in regions}
    assert by_code["ON"]["count"] == 2
    assert by_code["NY"]["count"] == 1
    assert sum(item["count"] for item in regions) == 3
    assert set(regions[0]) == {"country", "region_code", "count"}


def test_embedding_readiness_accepts_global_and_source_scopes(database, run):
    repo = RecommendationRepository(database.pool)
    config = EmbeddingConfig(
        provider="Ollama",
        model="qwen3-embedding:0.6b",
        dimensions=768,
    )
    assert run(repo.has_embeddings(config)) is False
    assert run(repo.has_embeddings(config, source="public")) is False


def test_list_jobs_for_recommendation_excludes_tracked(database, run):
    kept = seed_job(title="Python Engineer", region_code="ON", country="CA")
    excluded = seed_job(title="Exclude Me", region_code="BC", country="CA")

    from uuid import UUID

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    rows = run(
        repo.list_jobs_for_recommendation(
            skills=["python"],
            exclude_public_ids=[UUID(excluded)],
            limit=10,
        )
    )

    returned = {str(row["item"].id) for row in rows}
    assert returned == {kept}


def test_recommendation_fallback_filters_before_limit(database, run):
    seed_job(title="Unrelated Python Role", region_code="NY", country="US")
    kept = seed_job(
        title="Backend Python Intern",
        region_code="ON",
        country="CA",
        work_mode="remote",
    )

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    rows = run(
        repo.list_jobs_for_recommendation(
            skills=["python"],
            exclude_public_ids=[],
            target_roles=["backend"],
            locations=["toronto"],
            work_modes=["remote"],
            limit=1,
        )
    )
    assert [str(row["item"].id) for row in rows] == [kept]


def test_list_jobs_filters_by_region(database, run):
    seed_job(region_code="ON", country="CA", title="Toronto Role")
    seed_job(region_code="NY", country="US", title="New York Role")

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    page = run(repo.list_jobs(JobListFilters(region="ON", limit=10)))

    assert page.total_count == 1
    assert page.items[0].title == "Toronto Role"
    assert page.items[0].location.region_code == "ON"


def test_list_jobs_filters_multiple_regions_and_work_modes(database, run):
    seed_job(region_code="ON", country="CA", title="Toronto Role", work_mode="hybrid")
    seed_job(region_code="NY", country="US", title="New York Role", work_mode="remote")
    seed_job(region_code="BC", country="CA", title="Vancouver Role", work_mode="onsite")

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    page = run(
        repo.list_jobs(
            JobListFilters(
                regions=["ON,CA", "NY,US"],
                work_modes=["hybrid", "remote"],
                limit=10,
            )
        )
    )

    assert {item.title for item in page.items} == {"Toronto Role", "New York Role"}


def test_list_jobs_relevance_sort_and_cursor_are_stable(database, run):
    strong = seed_job(
        title="Python Backend Engineer",
        company="Python Backend Systems",
        description="Build Python backend services.",
    )
    weak = seed_job(
        title="Backend Python Developer",
        description="Maintain services using Python.",
    )

    from wecanfindintern.db.read_repository import JobReadRepository

    repo = JobReadRepository(database.pool)
    first = run(
        repo.list_jobs(
            JobListFilters(
                query="python backend",
                sort_by_relevance=True,
                limit=1,
            )
        )
    )
    assert str(first.items[0].id) == strong
    assert first.total_count == 2
    assert first.has_more is True
    assert first.next_cursor

    second = run(
        repo.list_jobs(
            JobListFilters(
                query="python backend",
                sort_by_relevance=True,
                cursor=first.next_cursor,
                limit=1,
            )
        )
    )
    assert [str(item.id) for item in second.items] == [weak]
    assert second.has_more is False


def test_job_detail_and_salary_filters_use_hourly_rates(database, run):
    import psycopg

    from tests.integration.conftest import TEST_DATABASE_URL
    from wecanfindintern.db.read_repository import JobReadRepository

    paid = seed_job(title="Paid Intern")
    seed_job(title="Unpaid Listing")
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        connection.execute(
            "UPDATE jobs SET salary_min=30, salary_max=40, description='## Role\n\n- Python' "
            "WHERE job_id=%s",
            (paid,),
        )
        connection.execute("UPDATE public_job_sync SET synced_at=now()")

    repo = JobReadRepository(database.pool)
    page = run(repo.list_jobs(JobListFilters(hourly_salary_min=35)))
    assert [str(item.id) for item in page.items] == [paid]
    assert page.last_updated_at is not None
    assert run(repo.list_jobs(JobListFilters(hourly_salary_max=25))).items == []
    assert run(repo.list_jobs(JobListFilters(has_salary=False))).total_count == 1

    from uuid import UUID

    detail = run(repo.get_job(UUID(paid)))
    assert detail.schema_version == "job-detail.v5"
    assert detail.description == "## Role\n\n- Python"
    assert (detail.salary.minimum, detail.salary.maximum) == (30, 40)
    assert detail.location.text == "Toronto, Ontario, Canada"
    assert detail.sources == []

    facets = run(repo.job_facets())
    assert {item.value for item in facets.work_modes} == {"remote"}


@pytest.mark.parametrize(
    ("minimum", "maximum", "expected"),
    [
        (30, 40, "$30.00–$40.00/hr"),
        (30, 30, "$30.00/hr"),
        (30.5, None, "from $30.50/hr"),
        (None, 40.5, "up to $40.50/hr"),
        (0, None, "from $0.00/hr"),
        (None, None, None),
    ],
)
def test_bookmark_copies_the_public_job_with_hourly_salary(
    database, run, minimum, maximum, expected
):
    from uuid import UUID

    import psycopg

    from tests.integration.conftest import TEST_DATABASE_URL
    from wecanfindintern.tracker.repository import TrackerRepository

    description = (
        "## Role\n\n- Python\n  - FastAPI\n\n| Skill | Level |\n| --- | --- |\n| SQL | 1 |"
    )
    job_id = seed_job(
        title="Platform Intern", location_text="Remote, CA", description=description
    )
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        connection.execute(
            "UPDATE jobs SET salary_min=%s, salary_max=%s WHERE job_id=%s",
            (minimum, maximum, job_id),
        )
        connection.execute(
            "INSERT INTO job_sources (job_id, source, source_url, source_fingerprint) "
            "SELECT id, 'greenhouse', 'https://example.com/1', %s FROM jobs WHERE job_id=%s",
            (bytes(32), job_id),
        )

    tracked = run(TrackerRepository(database.pool).bookmark_job(UUID(job_id)))

    assert tracked.title == "Platform Intern"
    assert tracked.job_id == UUID(job_id)
    assert tracked.salary_text == expected
    assert tracked.location_text == "Remote, CA"
    assert tracked.job_description == description
    assert tracked.job_url == "https://example.com/1"
