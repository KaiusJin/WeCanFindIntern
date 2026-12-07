"""Pydantic contracts for feedback telemetry, explicit preferences, and overrides."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "impression",
    "open",
    "dwell",
    "save",
    "unsave",
    "dismiss",
    "apply",
    "interview",
    "offer",
    "reject",
    "more_like",
    "less_like",
]

Surface = Literal["jobs_board", "waterlooworks_board", "assistant", "plan", "tracker"]

DismissReason = Literal[
    "location",
    "seniority",
    "company",
    "role",
    "work_mode",
    "compensation",
    "other",
]

EventOrigin = Literal["user", "sync"]
OverrideAction = Literal["pin", "ban", "reset"]


class JobFeatureSnapshot(BaseModel):
    company: str = ""
    role_family: str = "other"
    seniority: str = "intern"
    location: str = ""
    region: str = ""
    work_mode: str = ""
    opportunity_type: str = ""
    skills: list[str] = Field(default_factory=list)
    term: str = ""


class InteractionEventIn(BaseModel):
    event_type: EventType
    job_source: Literal["public", "waterloo_work"] = "public"
    job_id: str = Field(min_length=1, max_length=255)
    surface: Surface
    request_id: str | None = Field(default=None, max_length=120)
    rank: int | None = Field(default=None, ge=0, le=5000)
    dwell_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    reason: DismissReason | None = None
    reason_text: str | None = Field(default=None, max_length=500)
    features: dict[str, Any] | None = None
    origin: EventOrigin = "user"
    occurred_at: datetime | None = None


class InteractionEventBatchRequest(BaseModel):
    events: list[InteractionEventIn] = Field(min_length=1, max_length=100)


class InteractionEventRecord(BaseModel):
    id: str
    occurred_at: datetime
    event_type: EventType
    job_source: str
    job_id: str
    surface: Surface
    request_id: str | None = None
    rank: int | None = None
    dwell_ms: int | None = None
    reason: str | None = None
    reason_text: str | None = None
    features: dict[str, Any] = Field(default_factory=dict)
    origin: EventOrigin = "user"


class CareerPreferenceItem(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: Any = None
    hard: bool = False
    updated_at: datetime | None = None


class CareerPreferencesResponse(BaseModel):
    items: list[CareerPreferenceItem] = Field(default_factory=list)


class CareerPreferencesUpdateRequest(BaseModel):
    items: list[CareerPreferenceItem] = Field(default_factory=list, max_length=50)


class FeedbackOverride(BaseModel):
    feature: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=200)
    action: OverrideAction
    created_at: datetime | None = None


class FeedbackOverrideRequest(BaseModel):
    feature: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=200)
    action: OverrideAction


class FeedbackOverrideDeleteRequest(BaseModel):
    feature: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=200)


class FeedbackInsightsResponse(BaseModel):
    model_version: int = 0
    event_count: int = 0
    computed_at: datetime | None = None
    affinities: dict[str, dict[str, float]] = Field(default_factory=dict)
    competitiveness: dict[str, dict[str, float]] = Field(default_factory=dict)
    overrides: list[FeedbackOverride] = Field(default_factory=list)
