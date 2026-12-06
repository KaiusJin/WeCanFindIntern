"""Per-execution context passed to LangGraph workflows (never checkpointed)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from wecanfindintern.agent.contracts import AgentDeps
    from wecanfindintern.agent.repository import AgentRepository


@dataclass(slots=True)
class RunContext:
    deps: AgentDeps
    repo: AgentRepository
    session_id: UUID
    workflow_id: UUID | None = None
    language: str = "en"
