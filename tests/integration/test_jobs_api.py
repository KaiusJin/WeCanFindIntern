"""HTTP contracts backed by a real database populated from feed packages."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from tests.integration.test_job_sync import apply, feed_row, reset_cursor, source
from wecanfindintern.api.routes.jobs import jobs_router
from wecanfindintern.api.routes.tracker import tracker_router
from wecanfindintern.application.job_models import JobListFilters
from wecanfindintern.db import read_repository
from wecanfindintern.db.read_repository import JobReadRepository

pytestmark = pytest.mark.db


@pytest.fixture
def api(database, run, monkeypatch):
    reset_cursor()
    first, second = str(uuid4()), str(uuid4())
    ca = feed_row(first, title="Python Backend Intern")
    us = {
        **feed_row(second, title="Java Developer", sources=[source("lever", "us1", "ab")]),
        "company_name": "US Labs",
        "company_normalized": "us labs",
        "location_text": "Seattle, Washington, United States",
        "city": "Seattle",
        "region_code": "WA",
        "country_code": "US",
        "work_mode": "onsite",
        "job_category": "other",
        "job_subcategories": [],
        "skill_tags": ["java"],
        "date_posted": "2026-11-01",
        "published_sort_at": "2026-11-01T00:00:00+00:00",
        "description": None,
        "salary_min": None,
        "salary_max": None,
        "recruiting_season": None,
        "recruiting_year": None,
    }
    run(apply([ca, us], 1, snapshot=True))
    monkeypatch.setattr(read_repository, "_facets_cache_at", 0)
    monkeypatch.setattr(read_repository, "_facets_cache_payload", None)
    app = FastAPI()
    app.state.database = database
    app.include_router(jobs_router)
    app.include_router(tracker_router)

    async def request(method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.request(method, "/api/v1" + path, **kwargs)

    return request, ca, us


@pytest.mark.parametrize(
    "params",
    [
        {"query": "Python"},
        {"location": "Toronto"},
        {"country": "CA"},
        {"region": "ON,CA"},
        {"city": "Toronto"},
        {"company": "Acme Inc."},
        {"work_mode": "hybrid"},
        {"category": "software_engineering"},
        {"subcategory": "backend"},
        {"skill": "python"},
        {"season": "summer"},
        {"recruiting_year": 2027},
        {"recruiting_term": "Summer 2027"},
        {"has_recruiting_term": "true"},
        {"source": "greenhouse"},
        {"posted_after": "2026-11-15"},
        {"hourly_salary_min": "35"},
        {"hourly_salary_max": "35"},
        {"has_salary": "true"},
    ],
)
def test_job_api_filters_on_the_new_feed_fields(api, run, params):
    request, ca, _ = api
    response = run(request("GET", "/jobs", params=params))

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["schema_version"] == "job-page.v4"
    assert data["total_count"] == 1
    assert data["last_updated_at"] is not None
    assert [item["id"] for item in data["items"]] == [ca["job_id"]]


def test_job_api_pagination_facets_details_and_bookmark(api, run):
    request, ca, us = api
    first = run(request("GET", "/jobs", params={"limit": 1})).json()
    assert first["total_count"] == 2
    assert first["items"][0]["id"] == ca["job_id"]
    assert first["has_more"] and first["next_cursor"]
    second = run(
        request("GET", "/jobs", params={"limit": 1, "cursor": first["next_cursor"]})
    ).json()
    assert [item["id"] for item in second["items"]] == [us["job_id"]]
    assert not second["has_more"]

    facets = run(request("GET", "/jobs/facets")).json()
    assert facets["schema_version"] == "job-facets.v3"
    assert {item["value"] for item in facets["countries"]} == {"US", "CA"}
    assert "opportunity_types" not in facets and "schedule_types" not in facets
    geo = run(request("GET", "/jobs/geo-distribution")).json()
    assert geo["total"] == 2
    assert geo["by_country"] == {"US": 1, "CA": 1}
    assert all(set(item) == {"country", "region_code", "count"} for item in geo["regions"])

    detail = run(request("GET", f"/jobs/{ca['job_id']}")).json()
    assert detail["schema_version"] == "job-detail.v5"
    assert detail["description"] == ca["description"]
    assert detail["location"] == {
        "text": ca["location_text"],
        "city": "Toronto",
        "region_code": "ON",
        "country_code": "CA",
    }
    assert set(detail["salary"]) == {"minimum", "maximum"}
    assert float(detail["salary"]["maximum"]) == 45.5
    assert set(detail["sources"][0]) == {"source", "source_job_id", "url", "direct_url"}
    assert "requirement_tags" not in detail and "opportunity_type" not in detail
    unpaid = run(request("GET", "/jobs", params={"has_salary": "false"})).json()
    assert [item["id"] for item in unpaid["items"]] == [us["job_id"]]
    assert unpaid["items"][0]["salary"] is None

    saved = run(request("PUT", f"/tracker/bookmarks/{ca['job_id']}"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["job_description"] == ca["description"]
    assert saved.json()["salary_text"] == "$30.00–$45.50/hr"
    assert run(request("GET", f"/jobs/{uuid4()}")).status_code == 404
    assert run(request("GET", "/jobs", params={"cursor": "invalid"})).status_code == 422
    assert run(request("GET", "/jobs", params={"hourly_salary_min": "bad"})).status_code == 422


def test_relevance_search_halves_the_rank_of_jobs_older_than_a_month(database, run):
    reset_cursor()
    now = datetime.now(UTC)
    # The stale job matches "rust" in its title and skills (A + B weight), the fresh
    # one only in its title (A), so the stale job ranks first unless it is down-weighted.
    stale = {
        **feed_row(str(uuid4()), title="Rust Intern", sources=[source("lever", "s", "a1")]),
        "skill_tags": ["rust"],
        "published_sort_at": (now - timedelta(days=60)).isoformat(),
    }
    fresh = {
        **feed_row(str(uuid4()), title="Rust Intern", sources=[source("lever", "f", "b2")]),
        "skill_tags": [],
        "published_sort_at": (now - timedelta(days=2)).isoformat(),
    }
    run(apply([stale, fresh], 1, snapshot=True))
    repository = JobReadRepository(database.pool)

    first = run(repository.list_jobs(JobListFilters(query="rust", sort_by_relevance=True, limit=1)))
    second = run(
        repository.list_jobs(
            JobListFilters(query="rust", sort_by_relevance=True, limit=1, cursor=first.next_cursor)
        )
    )

    assert [str(item.id) for item in first.items + second.items] == [
        fresh["job_id"],
        stale["job_id"],
    ]
    assert second.has_more is False


def test_facets_keep_the_most_common_values_when_truncated(database, run, monkeypatch):
    reset_cursor()
    monkeypatch.setattr(read_repository, "_facets_cache_at", 0)
    monkeypatch.setattr(read_repository, "_facets_cache_payload", None)
    rare = {
        **feed_row(str(uuid4()), sources=[source("lever", "rare", "c3")]),
        "skill_tags": [f"a{index:03}" for index in range(120)],
    }
    common = [
        {
            **feed_row(str(uuid4()), sources=[source("lever", f"c{index}", f"d{index}")]),
            "skill_tags": ["zzz"],
        }
        for index in range(3)
    ]
    run(apply([rare, *common], 1, snapshot=True))

    facets = run(JobReadRepository(database.pool).job_facets())

    assert len(facets.skills) == 100
    assert (facets.skills[0].value, facets.skills[0].count) == ("zzz", 3)
