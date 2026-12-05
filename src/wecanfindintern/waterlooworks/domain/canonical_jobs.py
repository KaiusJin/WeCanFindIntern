"""Local classification contract still used by WaterlooWorks storage."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from wecanfindintern.domain.classification import (
    JobCategory,
    OpportunityType,
    ScheduleType,
    classify_job,
)
from wecanfindintern.domain.location import Location
from wecanfindintern.domain.normalization import normalize_employment_types, normalize_text
from wecanfindintern.waterlooworks.domain.normalized_job import NormalizedJob, WorkMode


class CanonicalJobInput(BaseModel):
    title: str
    company_name: str | None
    location: Location
    work_mode: WorkMode
    opportunity_type: OpportunityType
    schedule_types: list[ScheduleType] = Field(default_factory=list)
    primary_schedule_type: ScheduleType
    job_category: JobCategory
    job_subcategories: list[str] = Field(default_factory=list)
    skill_tags: list[str] = Field(default_factory=list)
    requirement_tags: list[str] = Field(default_factory=list)
    display_tags: list[str] = Field(default_factory=list)
    classification_version: int
    date_posted: date | None = None
    job_function: str | None = None
    description: str | None = None
    source_url: str
    direct_url: str | None = None


def canonical_job_from_normalized(job: NormalizedJob) -> CanonicalJobInput:
    """Classify a local posting without the cloud collector's deduplication metadata."""

    work_mode = derive_work_mode(job)
    classification = classify_job(
        title=job.title,
        description=job.description,
        employment_types=normalize_employment_types(job.employment_types),
        work_mode=work_mode.value,
    )

    return CanonicalJobInput(
        title=job.title,
        company_name=job.company_name,
        location=job.location,
        work_mode=work_mode,
        opportunity_type=classification.opportunity_type,
        schedule_types=classification.schedule_types,
        primary_schedule_type=classification.primary_schedule_type,
        job_category=classification.job_category,
        job_subcategories=classification.job_subcategories,
        skill_tags=classification.skill_tags,
        requirement_tags=classification.requirement_tags,
        display_tags=classification.display_tags,
        classification_version=classification.classification_version,
        date_posted=job.date_posted,
        job_function=job.job_function,
        description=job.description,
        source_url=job.source_url,
        direct_url=job.direct_url,
    )


def derive_work_mode(job: NormalizedJob) -> WorkMode:
    """The source's workplace text, then a Remote location, then the description."""
    source_value = normalize_text(job.work_from_home_type)
    if "hybrid" in source_value:
        return WorkMode.HYBRID
    if "remote" in source_value or job.is_remote is True:
        return WorkMode.REMOTE
    if job.location.normalized == WorkMode.REMOTE.value:
        return WorkMode.REMOTE
    inferred = infer_work_mode_from_text(job.description)
    if inferred:
        return inferred
    # False only means the source did not classify it as remote; it does not prove onsite.
    return WorkMode.UNKNOWN


def infer_work_mode_from_text(description: str | None) -> WorkMode | None:
    """Infer only explicit work-mode wording from a job description."""

    text = normalize_text(description)
    if not text:
        return None
    if "hybrid" in text:
        return WorkMode.HYBRID
    if any(
        token in text
        for token in ("fully remote", "100 remote", "work remotely", "remote position")
    ):
        return WorkMode.REMOTE
    if any(token in text for token in ("on site", "onsite", "in person", "work at our")):
        return WorkMode.ONSITE
    return None
