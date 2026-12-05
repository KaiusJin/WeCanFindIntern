"""Shared SQL projection and row adapter for public jobs."""

from __future__ import annotations

from typing import Any

from wecanfindintern.application.job_models import (
    JobListItem,
    LocationResponse,
    RecruitingTermResponse,
    SalaryResponse,
)
from wecanfindintern.db.helpers import loads_json, parse_date, parse_dt, parse_uuid

JOB_SELECT = """
    j.id AS internal_id,
    j.job_id,
    j.title,
    j.company_name,
    j.location_text,
    j.city,
    j.region_code,
    j.country_code,
    j.work_mode,
    j.job_category,
    j.job_subcategories,
    j.date_posted,
    j.published_sort_at,
    j.salary_min,
    j.salary_max,
    j.recruiting_season,
    j.recruiting_year,
    j.skill_tags,
    j.source_count
"""


def job_list_item(row: dict[str, Any]) -> JobListItem:
    salary = None
    if row["salary_min"] is not None or row["salary_max"] is not None:
        salary = SalaryResponse(minimum=row["salary_min"], maximum=row["salary_max"])
    recruiting_term = None
    if row["recruiting_season"] is not None and row["recruiting_year"] is not None:
        recruiting_term = RecruitingTermResponse(
            season=row["recruiting_season"],
            year=int(row["recruiting_year"]),
            display_name=f"{row['recruiting_season'].title()} {row['recruiting_year']}",
        )
    return JobListItem(
        id=parse_uuid(row["job_id"]),
        title=row["title"],
        company_name=row["company_name"],
        location=LocationResponse(
            text=row["location_text"],
            city=row["city"],
            region_code=row["region_code"],
            country_code=row["country_code"],
        ),
        work_mode=row["work_mode"],
        job_category=row["job_category"],
        job_subcategories=loads_json(row["job_subcategories"], []) or [],
        date_posted=parse_date(row["date_posted"]),
        published_at=parse_dt(row["published_sort_at"]),
        salary=salary,
        recruiting_term=recruiting_term,
        skill_tags=loads_json(row["skill_tags"], []) or [],
        source_count=int(row["source_count"] or 0),
    )
