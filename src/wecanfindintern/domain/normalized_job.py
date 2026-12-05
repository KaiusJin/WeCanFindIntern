"""Local posting input used by the WaterlooWorks adapter.

Public jobs arrive through job_feed and do not use this normalization contract.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field

from wecanfindintern.domain.location import Location


class WorkMode(StrEnum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class NormalizedJob(BaseModel):
    source_job_id: str
    source_url: str
    direct_url: str | None = None
    title: str
    company_name: str | None = None
    location_text: str | None = None
    location: Location = Field(default_factory=Location)
    date_posted: date | None = None
    employment_types: list[str] = Field(default_factory=list)
    is_remote: bool = False
    job_function: str | None = None
    description: str | None = None
    work_from_home_type: str | None = None
