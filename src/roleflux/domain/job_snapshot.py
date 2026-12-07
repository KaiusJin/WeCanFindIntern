"""Shared read-only job snapshot value object passed across Catalog and Tracker."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PublicJobSnapshot:
    """Read-only projection of a public catalog job used for cross-context bookmarking."""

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
