"""Dependency and error contracts shared by Agent modules."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.llm.config import LlmConfig, LlmTiers
from wecanfindintern.llm.embeddings import EmbeddingConfig
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.recommendations.repository import RecommendationRepository
from wecanfindintern.tracker.repository import TrackerRepository


class ToolError(RuntimeError):
    """A failure with a stable error type for the UI and logs."""

    def __init__(self, error_type: str, message: str) -> None:
        self.error_type = error_type
        super().__init__(message)


async def _no_preferences() -> dict[str, str]:
    return {}


@dataclass(slots=True)
class AgentDeps:
    job_repo: JobReadRepository
    tracker_repo: TrackerRepository
    profile_repo: ProfileRepository
    waterlooworks: Any
    llm: LlmTiers | None = None
    embedding_config: EmbeddingConfig | None = None
    memory: Any = None
    recommendation_repo: RecommendationRepository | None = None
    # Context facades wired by the composition root (knowledge, feedback, growth).
    services: dict[str, Any] = field(default_factory=dict)
    # Legacy scoring preferences (TARGET_ROLES, TARGET_LOCATIONS, WORK_MODE).
    load_preferences: Callable[[], Awaitable[dict[str, str]]] = _no_preferences

    @property
    def llm_config(self) -> LlmConfig | None:
        """The fast tier, used by single-step capabilities."""

        return self.llm.fast if self.llm is not None else None

    @llm_config.setter
    def llm_config(self, config: LlmConfig | None) -> None:
        self.llm = LlmTiers.single(config) if config is not None else None

    def service(self, name: str) -> Any:
        try:
            return self.services[name]
        except KeyError as error:
            raise ToolError("service_unavailable", f"{name} is not available.") from error
