"""Pure domain rules, invariants, and ports for the Application Tracker context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackerOrigin,
    application_stage_label,
)

PLATFORM_BOOKMARK_EDITABLE_FIELDS = frozenset({"stage", "applied_at"})

_SOURCE_TYPE_ALIASES = {
    "linkedin": "linkedin",
    "indeed": "indeed",
    "glassdoor": "glassdoor",
    "zip_recruiter": "zip_recruiter",
    "ziprecruiter": "zip_recruiter",
    "google": "google",
    "google_jobs": "google",
    "waterloo_work": "waterloo_work",
    "waterlooworks": "waterloo_work",
}

_STAGE_TIMESTAMP_COLUMNS = {
    ApplicationStage.APPLIED: "applied_at",
    ApplicationStage.INTERVIEW: "interview_at",
    ApplicationStage.OFFER: "offer_at",
    ApplicationStage.REJECTED: "rejected_at",
}


@dataclass(frozen=True, slots=True)
class PublicJobSnapshot:
    """Read-only projection of a public catalog job needed to create a bookmark."""

    job_id: str
    company_name: str
    title: str
    location_text: str | None
    work_mode: str | None
    description: str | None
    salary_min: float | None
    salary_max: float | None
    job_url: str | None
    job_source: str | None


class PublicJobLookupPort(Protocol):
    """Port implemented by the Catalog context to look up a public job snapshot."""

    async def get_bookmark_snapshot(self, job_id: UUID) -> PublicJobSnapshot | None: ...


def guard_platform_bookmark_update(origin_type: str, fields_set: set[str]) -> None:
    """Enforce that platform-bookmarked jobs only allow workflow edits."""

    if origin_type != TrackerOrigin.PLATFORM_BOOKMARK.value:
        return
    forbidden = fields_set - PLATFORM_BOOKMARK_EDITABLE_FIELDS
    if forbidden:
        fields = ", ".join(sorted(forbidden))
        raise ValueError(f"Platform job fields are read-only: {fields}")


def can_unbookmark_stage(stage: str) -> bool:
    """Only 'interested' bookmarks can be unbookmarked without losing application progress."""

    return stage == ApplicationStage.INTERESTED.value


def stage_timestamp_column(stage: ApplicationStage) -> str | None:
    """Return the milestone timestamp column associated with entering a stage."""

    return _STAGE_TIMESTAMP_COLUMNS.get(stage)


def resolve_bookmark_source_type(raw_source: str | None) -> str:
    """Normalize a catalog source identifier into a tracker source_type."""

    return _SOURCE_TYPE_ALIASES.get((raw_source or "").lower(), "wecanfindintern")


def format_stage_change_event(
    previous_stage: str | ApplicationStage, new_stage: str | ApplicationStage
) -> tuple[str, str]:
    """Return (title, details) for a stage-transition timeline event."""

    prev_title = application_stage_label(previous_stage)
    new_title = application_stage_label(new_stage)
    return new_title, f"{prev_title} → {new_title}"


def format_external_status_event(
    previous_status: str | None, new_status: str
) -> tuple[str, str]:
    """Return (title, details) for an external status sync event."""

    old_status = previous_status or "Not previously synced"
    return "WaterlooWorks status updated", f"{old_status} → {new_status}"


def compute_response_rate(responded: int, submitted: int) -> float:
    """Compute percentage of submitted applications that received an interview or offer."""

    return round(responded / submitted * 100, 1) if submitted else 0.0
