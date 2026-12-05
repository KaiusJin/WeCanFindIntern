"""Shared SQL projections and row mappers for the Application Tracker repository."""

from __future__ import annotations

from typing import Any

from wecanfindintern.db.helpers import parse_date, parse_dt, parse_uuid
from wecanfindintern.tracker.models import TrackedApplication, TrackerEvent

APPLICATION_COLUMNS = """
    public_id AS id, job_id, external_job_id, company_name, title, location_text, work_mode,
    job_url, job_description, application_deadline, salary_text, origin_type,
    source_type AS source, stage, external_stage, external_status,
    applied_at, created_at, updated_at
"""

BOOKMARK_CREATED_DETAILS = "Opportunity saved to pipeline"


def decode_application(row: dict[str, Any]) -> TrackedApplication:
    return TrackedApplication.model_validate(
        {
            **row,
            "id": parse_uuid(row["id"]),
            "job_id": parse_uuid(row["job_id"]),
            "application_deadline": parse_date(row["application_deadline"]),
            "applied_at": parse_dt(row["applied_at"]),
            "created_at": parse_dt(row["created_at"]),
            "updated_at": parse_dt(row["updated_at"]),
        }
    )


def decode_event(row: dict[str, Any]) -> TrackerEvent:
    return TrackerEvent.model_validate(
        {
            **row,
            "id": parse_uuid(row["id"]),
            "application_id": parse_uuid(row["application_id"]),
            "occurred_at": parse_dt(row["occurred_at"]),
            "created_at": parse_dt(row["created_at"]),
        }
    )
