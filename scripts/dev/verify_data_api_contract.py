#!/usr/bin/env python3
"""Verify the public job API contract against the configured database."""

from __future__ import annotations

import asyncio

from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.catalog.models import JobListFilters
from wecanfindintern.db.pool import Database
from wecanfindintern.platform.config import Settings

# Fields the published feed no longer carries; the API must not expose them.
REMOVED_FIELDS = {
    "seniority",
    "seniority_level",
    "education_levels",
    "experience_min_years",
    "experience_max_years",
    "experience_range",
    "opportunity_type",
    "employment_types",
    "schedule_types",
    "primary_schedule_type",
    "display_tags",
    "requirement_tags",
    "source_skills",
    "job_function",
    "company_industry",
    "company_website_url",
    "company_logo_url",
    "contact_emails",
    "vacancy_count",
    "classification_version",
    "first_seen_at",
    "last_seen_at",
}
REMOVED_LOCATION_FIELDS = {"display_name", "region_name", "region_type", "country_name"}
REMOVED_SALARY_FIELDS = {
    "interval",
    "currency",
    "source",
    "annualized_minimum",
    "annualized_maximum",
}
REMOVED_FACETS = {"opportunity_types", "schedule_types"}


async def verify() -> None:
    database = Database(Settings.from_env())
    await database.open()
    try:
        repository = JobReadRepository(database.catalog)
        page = await repository.list_jobs(JobListFilters(limit=1))
        if not page.items:
            raise RuntimeError("database contains no jobs")
        detail = await repository.get_job(page.items[0].id)
        if detail is None:
            raise RuntimeError("job detail lookup failed")
        facets = await repository.job_facets()

        detail_payload = detail.model_dump()
        exposed = REMOVED_FIELDS.intersection(detail_payload)
        exposed |= REMOVED_LOCATION_FIELDS.intersection(detail_payload["location"])
        if detail_payload["salary"] is not None:
            exposed |= REMOVED_SALARY_FIELDS.intersection(detail_payload["salary"])
        exposed |= REMOVED_FACETS.intersection(facets.model_dump())
        exposed |= {"first_seen_at", "last_seen_at"}.intersection(
            field for source in detail_payload["sources"] for field in source
        )
        if exposed:
            raise RuntimeError(f"removed fields are still exposed: {exposed}")
        if "skill_tags" not in detail_payload or "skills" in detail_payload:
            raise RuntimeError("detail skill contract must expose skill_tags, not ambiguous skills")

        print(
            {
                "page_schema": page.schema_version,
                "detail_schema": detail.schema_version,
                "facets_schema": facets.schema_version,
                "removed_fields_exposed": False,
            }
        )
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(verify())
