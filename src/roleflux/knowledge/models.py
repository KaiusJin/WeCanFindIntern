"""Pydantic models for the Knowledge Wiki bounded context."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ClaimKind = Literal[
    "identity",
    "education",
    "experience",
    "project",
    "skill",
    "achievement",
    "interest",
    "goal",
    "constraint",
    "work_style",
]

ClaimSourceType = Literal[
    "profile",
    "resume",
    "user_statement",
    "interview",
    "plan_task",
    "user_edit",
    "inference",
]

ClaimStatus = Literal["active", "pending", "superseded", "rejected"]


class ClaimDraft(BaseModel):
    kind: ClaimKind
    subject_key: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=1, max_length=1000)
    attributes: dict[str, Any] = Field(default_factory=dict)
    evidence: str = Field(default="", max_length=1000)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class KnowledgeClaim(BaseModel):
    id: str
    kind: ClaimKind
    subject_key: str
    statement: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    evidence: str = ""
    source_type: ClaimSourceType
    source_ref: str | None = None
    confidence: float = 0.85
    status: ClaimStatus = "active"
    superseded_by: str | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgePage(BaseModel):
    id: str
    slug: str
    kind: str
    title: str
    body_md: str
    claim_ids: list[str] = Field(default_factory=list)
    version: int = 1
    updated_at: datetime


class KnowledgePageVersion(BaseModel):
    page_id: str
    version: int
    body_md: str
    claim_ids: list[str] = Field(default_factory=list)
    change_note: str = ""
    created_at: datetime


class KnowledgeSkill(BaseModel):
    skill_key: str
    display: str
    category: str = ""
    level: int = Field(default=1, ge=0, le=4)
    evidence_count: int = 1
    last_used: str | None = None
    claim_ids: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class CoverageGap(BaseModel):
    id: str
    page: str
    field: str
    subject_key: str
    importance: int = Field(default=5, ge=1, le=10)
    question: str
    why: str = ""


class ClaimConflict(BaseModel):
    id: str
    subject_key: str
    existing_claim_id: str
    existing_statement: str
    incoming_statement: str
    question: str


class WikiSearchHit(BaseModel):
    page_id: str
    slug: str
    title: str
    chunk_index: int
    text: str
    score: float


class PageUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body_md: str = Field(max_length=60_000)
    change_note: str = Field(default="Manual edit", max_length=300)


class ClaimDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "edit"]
    statement: str | None = Field(default=None, max_length=1000)
    attributes: dict[str, Any] | None = None


class ProfileSyncChange(BaseModel):
    id: str
    section: str
    field: str
    before: Any = None
    after: Any = None


class ExtractedClaimsBatch(BaseModel):
    claims: list[ClaimDraft] = Field(default_factory=list)


class DraftedPageOutput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(min_length=1, max_length=40_000)
    claim_ids: list[str] = Field(default_factory=list)
