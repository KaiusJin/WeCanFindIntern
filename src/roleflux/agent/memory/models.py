"""Data contracts for agent memory."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class MemoryMessage:
    id: UUID
    session_id: UUID
    role: str
    content: str
    token_count: int
    created_at: datetime


@dataclass(frozen=True)
class SessionMemoryState:
    session_id: UUID
    summary_text: str | None
    summary_json: str | None
    summary_version: int
    summary_token_count: int
    summary_covers_through_message_id: UUID | None
    extraction_covers_through_message_id: UUID | None


@dataclass(frozen=True)
class ConversationSummary:
    session_id: UUID
    version: int
    summary_text: str
    summary_json: str
    token_count: int
    covered_message_count: int
    covers_through_message_id: UUID | None
    provider: str
    model: str


@dataclass(frozen=True)
class WindowSelection:
    window: list[MemoryMessage]
    token_count: int
    clipped_message_ids: list[UUID]
    excluded_message_count: int


@dataclass(frozen=True)
class WorkingContext:
    """Assembled short-term + long-term context for one turn."""

    session_id: UUID
    summary_text: str | None
    window: list[MemoryMessage]
    window_token_count: int = 0
    summary_token_count: int = 0
    diagnostics: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MaintenanceReport:
    session_id: UUID
    summarized: bool
    summary_version: int | None
    evicted_message_count: int
    errors: list[str] = field(default_factory=list)
