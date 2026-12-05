"""Rule-based taxonomy and tag classification shared across job sources."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from pydantic import BaseModel, Field

from wecanfindintern.domain.classification_rules import (
    CATEGORY_RULES,
    CLASSIFICATION_VERSION,
    REQUIREMENT_RULES,
    SKILL_RULES,
    SUBCATEGORY_RULES,
    JobCategory,
    OpportunityType,
    ScheduleType,
)

__all__ = [
    "CATEGORY_RULES",
    "CLASSIFICATION_VERSION",
    "REQUIREMENT_RULES",
    "SKILL_RULES",
    "SUBCATEGORY_RULES",
    "JobCategory",
    "JobClassification",
    "OpportunityType",
    "ScheduleType",
    "build_display_tags",
    "classify_category",
    "classify_job",
    "classify_opportunity",
    "classify_schedules",
    "contains_any",
    "contains_phrase",
    "matching_labels",
    "normalize_for_matching",
    "normalize_tag",
    "unique_preserving_order",
]

class JobClassification(BaseModel):
    opportunity_type: OpportunityType
    schedule_types: list[ScheduleType] = Field(default_factory=list)
    primary_schedule_type: ScheduleType
    job_category: JobCategory
    job_subcategories: list[str] = Field(default_factory=list)
    skill_tags: list[str] = Field(default_factory=list)
    requirement_tags: list[str] = Field(default_factory=list)
    display_tags: list[str] = Field(default_factory=list)
    classification_version: int = CLASSIFICATION_VERSION


def classify_job(
    *,
    title: str,
    description: str | None,
    employment_types: Iterable[str] = (),
    source_skills: Iterable[str] = (),
    work_mode: str = "unknown",
) -> JobClassification:
    title_text = normalize_for_matching(title)
    description_text = normalize_for_matching(description)
    combined = f"{title_text} {description_text}".strip()
    employment = {normalize_for_matching(value).replace(" ", "_") for value in employment_types}

    opportunity = classify_opportunity(title_text, combined, employment)
    schedules = classify_schedules(title_text, combined, employment)
    category = classify_category(title_text, combined)
    # Role specialization is title-derived. Technologies merely mentioned in a JD
    # belong in skill_tags and must not silently redefine the role itself.
    subcategories = matching_labels(title_text, SUBCATEGORY_RULES)
    skills = unique_preserving_order(
        [normalize_tag(skill) for skill in source_skills if normalize_tag(skill)]
        + matching_labels(combined, SKILL_RULES)
    )
    requirements = matching_labels(combined, REQUIREMENT_RULES)
    display_tags = build_display_tags(
        opportunity=opportunity,
        schedules=schedules,
        category=category,
        work_mode=work_mode,
        skills=skills,
    )
    return JobClassification(
        opportunity_type=opportunity,
        schedule_types=schedules,
        primary_schedule_type=schedules[0] if schedules else ScheduleType.UNKNOWN,
        job_category=category,
        job_subcategories=subcategories,
        skill_tags=skills[:30],
        requirement_tags=requirements,
        display_tags=display_tags,
    )


def classify_opportunity(
    title: str,
    combined: str,
    employment: set[str],
) -> OpportunityType:
    if "co_op" in employment or contains_any(title, ("co op", "coop")):
        return OpportunityType.CO_OP
    if contains_any(title, ("intern", "internship", "summer student", "student placement")):
        return OpportunityType.INTERNSHIP
    if "new_grad" in employment or contains_any(
        title,
        ("new grad", "new graduate", "graduate program", "early career"),
    ):
        return OpportunityType.NEW_GRAD
    if contains_any(combined, ("apprentice", "apprenticeship")):
        return OpportunityType.APPRENTICESHIP
    if "internship" in employment:
        return OpportunityType.INTERNSHIP
    if "contract" in employment or contains_any(title, ("contract", "contractor")):
        return OpportunityType.CONTRACT
    if "temporary" in employment or contains_any(title, ("temporary", "temp position")):
        return OpportunityType.TEMPORARY
    if contains_any(title, ("seasonal",)):
        return OpportunityType.SEASONAL
    if title:
        return OpportunityType.REGULAR
    return OpportunityType.UNKNOWN


def classify_schedules(title: str, combined: str, employment: set[str]) -> list[ScheduleType]:
    schedules: list[ScheduleType] = []
    if "full_time" in employment or contains_any(title, ("full time", "fulltime")):
        schedules.append(ScheduleType.FULL_TIME)
    if "part_time" in employment or contains_any(title, ("part time", "parttime")):
        schedules.append(ScheduleType.PART_TIME)
    if not schedules and contains_any(combined, ("full time position", "full time hours")):
        schedules.append(ScheduleType.FULL_TIME)
    if not schedules and contains_any(combined, ("part time position", "part time hours")):
        schedules.append(ScheduleType.PART_TIME)
    if len(schedules) > 1:
        return [ScheduleType.FLEXIBLE, *schedules]
    return schedules or [ScheduleType.UNKNOWN]


def classify_category(title: str, combined: str) -> JobCategory:
    for category, patterns in CATEGORY_RULES:
        if contains_any(title, patterns):
            return category
    return JobCategory.OTHER


def build_display_tags(
    *,
    opportunity: OpportunityType,
    schedules: list[ScheduleType],
    category: JobCategory,
    work_mode: str,
    skills: list[str],
) -> list[str]:
    values = [opportunity.value, category.value]
    values.extend(item.value for item in schedules if item is not ScheduleType.UNKNOWN)
    if work_mode != "unknown":
        values.append(work_mode)
    values.extend(skills[:5])
    return unique_preserving_order(values)


def matching_labels(text: str, rules: dict[str, tuple[str, ...]]) -> list[str]:
    return [label for label, patterns in rules.items() if contains_any(text, patterns)]


def contains_any(text: str, patterns: Iterable[str]) -> bool:
    return any(contains_phrase(text, pattern) for pattern in patterns)


def contains_phrase(text: str, phrase: str) -> bool:
    normalized_phrase, pattern = _phrase_pattern(phrase)
    # Cheap substring check first: the word-boundary regex can only match where
    # the phrase occurs, and most phrases occur in few job descriptions.
    if not normalized_phrase or normalized_phrase not in text:
        return False
    return pattern.search(text) is not None


@lru_cache(maxsize=4096)
def _phrase_pattern(phrase: str) -> tuple[str, re.Pattern[str]]:
    normalized_phrase = normalize_for_matching(phrase)
    return normalized_phrase, re.compile(rf"(?<!\w){re.escape(normalized_phrase)}(?!\w)")


def normalize_for_matching(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w+#.]+", " ", text)
    return " ".join(text.split())


def normalize_tag(value: str) -> str:
    return normalize_for_matching(value).replace(" ", "_")[:80]


def unique_preserving_order(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
