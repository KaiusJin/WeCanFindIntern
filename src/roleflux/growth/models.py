"""Pydantic contracts for gap analysis, growth plans, tasks, and weekly check-ins."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

TargetKind = Literal["job", "job_set", "role_family"]
RequirementKind = Literal[
    "hard_skill",
    "soft_skill",
    "domain",
    "education",
    "experience_years",
    "authorization",
    "other",
]
PlanStatus = Literal["active", "paused", "completed", "abandoned"]
TaskStatus = Literal["todo", "doing", "done", "skipped"]
CheckinStatus = Literal["due", "done", "dismissed"]


class RequirementItem(BaseModel):
    skill_key: str = Field(min_length=1, max_length=120)
    display: str = Field(min_length=1, max_length=160)
    kind: RequirementKind = "hard_skill"
    must: bool = True
    level_hint: int | None = Field(default=None, ge=1, le=4)
    evidence: str = Field(default="", max_length=400)


class ExtractedRequirements(BaseModel):
    requirements: list[RequirementItem] = Field(default_factory=list)


class MatrixRow(BaseModel):
    skill_key: str
    display: str
    kind: RequirementKind = "hard_skill"
    frequency: int = 1
    sample_size: int = 1
    must_ratio: float = 1.0
    weight: float = 1.0
    level_hint: int | None = None
    evidence: list[str] = Field(default_factory=list)


class GapItem(BaseModel):
    skill_key: str
    display: str
    kind: RequirementKind = "hard_skill"
    current_level: int = 0
    target_level: int = 2
    gap: int = 0
    weight: float = 1.0
    severity: float = 0.0
    blocker_status: Literal["met", "unmet", "unknown"] | None = None
    why_important: str = ""
    transferable_claim_ids: list[str] = Field(default_factory=list)


class GapReport(BaseModel):
    id: str
    target_kind: TargetKind
    target: dict[str, Any] = Field(default_factory=dict)
    job_refs: list[dict[str, Any]] = Field(default_factory=list)
    requirement_matrix: list[MatrixRow] = Field(default_factory=list)
    gaps: list[GapItem] = Field(default_factory=list)
    readiness: float = 0.0
    wiki_version: int = 0
    created_at: datetime


class PlanTaskDraft(BaseModel):
    gap_keys: list[str] = Field(default_factory=list)
    week_index: int = Field(ge=1, le=52)
    due_date: str | None = None
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=2000)
    deliverable: str = Field(default="", max_length=400)
    est_hours: float = Field(default=1.5, ge=0.25, le=40.0)


class GeneratedPlanOutput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    tasks: list[PlanTaskDraft] = Field(default_factory=list)


class GapExplanation(BaseModel):
    skill_key: str
    why_important: str = Field(default="", max_length=500)
    transferable_claim_ids: list[str] = Field(default_factory=list)


class GapExplanationsOutput(BaseModel):
    explanations: list[GapExplanation] = Field(default_factory=list)


class PlanTask(BaseModel):
    id: str
    plan_id: str
    gap_keys: list[str] = Field(default_factory=list)
    week_index: int = 1
    due_date: str | None = None
    title: str
    detail: str = ""
    deliverable: str = ""
    est_hours: float = 1.0
    status: TaskStatus = "todo"
    completed_at: datetime | None = None
    note: str = ""
    sort_order: int = 0


class GrowthPlan(BaseModel):
    id: str
    gap_report_id: str | None = None
    title: str
    status: PlanStatus = "active"
    hours_per_week: float = 6.0
    start_date: str
    end_date: str
    cadence: str = "weekly"
    created_at: datetime
    updated_at: datetime


class GrowthPlanDetail(GrowthPlan):
    tasks: list[PlanTask] = Field(default_factory=list)


class PlanCheckin(BaseModel):
    id: str
    plan_id: str
    week_index: int
    status: CheckinStatus = "due"
    summary: str = ""
    adjustments: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    completed_at: datetime | None = None


class TodayTasksResponse(BaseModel):
    date: str
    tasks: list[PlanTask] = Field(default_factory=list)
    due_checkins: list[PlanCheckin] = Field(default_factory=list)


class TaskPatchRequest(BaseModel):
    status: TaskStatus | None = None
    note: str | None = Field(default=None, max_length=2000)
