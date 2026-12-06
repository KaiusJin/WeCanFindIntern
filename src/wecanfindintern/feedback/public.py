"""Public facade for the feedback bounded context."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.domain.learner import (
    LearnedFeedbackModel,
    compute_affinities_and_competitiveness,
)
from wecanfindintern.feedback.models import (
    CareerPreferenceItem,
    FeedbackInsightsResponse,
    FeedbackOverride,
    InteractionEventIn,
    InteractionEventRecord,
)
from wecanfindintern.feedback.repository import FeedbackRepository
from wecanfindintern.platform.events import DomainEvent

logger = logging.getLogger(__name__)

JobLoader = Callable[[str, str], Awaitable[Mapping[str, Any] | None]]

_STAGE_TO_EVENT: dict[str, str] = {
    "applied": "apply",
    "interview": "interview",
    "offer": "offer",
    "rejected": "reject",
}

_SOURCE_TYPE_MAP: dict[str, str] = {
    "waterloo_work": "waterloo_work",
    "waterlooworks": "waterloo_work",
    "public": "public",
    "platform": "public",
}


class FeedbackFacade:
    def __init__(self, store: SqliteStore, *, job_loader: JobLoader | None = None) -> None:
        self.repo = FeedbackRepository(store)
        self._job_loader = job_loader

    async def _resolve_features(
        self,
        job_source: str,
        job_id: str,
        provided: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if provided and provided.get("role_family"):
            return dict(provided)
        loaded: Mapping[str, Any] | None = None
        if self._job_loader is not None and job_id:
            try:
                loaded = await self._job_loader(job_source, job_id)
            except Exception:
                logger.debug("Job loader failed for %s:%s", job_source, job_id, exc_info=True)
        merged: dict[str, Any] = {}
        if loaded:
            merged.update(loaded)
        if provided:
            for key, value in provided.items():
                if value not in (None, "", []):
                    merged.setdefault(key, value)
        if not merged:
            return {}
        return extract_job_features(merged).model_dump()

    async def record_batch(self, events: list[InteractionEventIn]) -> list[str]:
        rows: list[dict[str, Any]] = []
        cache: dict[tuple[str, str], dict[str, Any]] = {}
        for event in events:
            if event.event_type == "dwell" and (event.dwell_ms or 0) < 3000:
                continue
            cache_key = (event.job_source, event.job_id)
            if event.features:
                features = await self._resolve_features(
                    event.job_source, event.job_id, event.features
                )
            elif cache_key in cache:
                features = cache[cache_key]
            else:
                features = await self._resolve_features(event.job_source, event.job_id)
                cache[cache_key] = features
            rows.append(
                {
                    "occurred_at": event.occurred_at,
                    "event_type": event.event_type,
                    "job_source": event.job_source,
                    "job_id": event.job_id,
                    "surface": event.surface,
                    "request_id": event.request_id,
                    "rank": event.rank,
                    "dwell_ms": event.dwell_ms,
                    "reason": event.reason,
                    "reason_text": event.reason_text,
                    "features": features,
                    "origin": event.origin,
                }
            )
        return await self.repo.record_events(rows)

    async def handle_tracker_event(self, event: DomainEvent) -> None:
        payload = event.payload
        raw_source = str(payload.get("source_type") or "public").strip().lower()
        job_source = _SOURCE_TYPE_MAP.get(raw_source, "public")
        job_id = str(
            payload.get("job_id")
            or payload.get("external_job_id")
            or payload.get("application_id")
            or ""
        ).strip()
        if not job_id:
            return

        origin = "sync" if payload.get("origin") == "sync" else "user"
        event_types: list[str] = []
        if event.type == "tracker.application_created":
            event_types.append("save")
            stage_event = _STAGE_TO_EVENT.get(str(payload.get("stage") or "").lower())
            if stage_event:
                event_types.append(stage_event)
        elif event.type == "tracker.application_deleted":
            event_types.append("unsave")
        elif event.type == "tracker.stage_changed":
            stage_event = _STAGE_TO_EVENT.get(str(payload.get("stage") or "").lower())
            if stage_event:
                event_types.append(stage_event)

        if not event_types:
            return

        features = await self._resolve_features(job_source, job_id, payload.get("job") or payload)
        rows = [
            {
                "event_type": etype,
                "job_source": job_source,
                "job_id": job_id,
                "surface": "tracker",
                "features": features,
                "origin": origin,
            }
            for etype in event_types
        ]
        await self.repo.record_events(rows)

    async def list_events(
        self, *, limit: int = 200, event_types: list[str] | None = None
    ) -> list[InteractionEventRecord]:
        return await self.repo.list_events(limit=limit, event_types=event_types)

    async def get_preferences(self) -> list[CareerPreferenceItem]:
        return await self.repo.get_preferences()

    async def set_preferences(
        self, items: list[CareerPreferenceItem]
    ) -> list[CareerPreferenceItem]:
        return await self.repo.put_preferences(items)

    async def legacy_preferences_dict(self) -> dict[str, str]:
        """Bridge explicit preferences into the legacy scoring dict shape."""

        items = {item.key: item.value for item in await self.repo.get_preferences()}
        out: dict[str, str] = {}
        for pref_key, legacy_key in (
            ("target_roles", "TARGET_ROLES"),
            ("locations", "TARGET_LOCATIONS"),
            ("work_modes", "WORK_MODE"),
        ):
            val = items.get(pref_key)
            if isinstance(val, list) and val:
                out[legacy_key] = ", ".join(str(x) for x in val)
            elif isinstance(val, str) and val.strip():
                out[legacy_key] = val.strip()
        return out

    async def list_overrides(self) -> list[FeedbackOverride]:
        return await self.repo.list_overrides()

    async def set_override(self, feature: str, value: str, action: str) -> list[FeedbackOverride]:
        return await self.repo.upsert_override(feature, value, action)

    async def remove_override(self, feature: str, value: str) -> bool:
        return await self.repo.delete_override(feature, value)

    async def get_insights(self) -> FeedbackInsightsResponse:
        return await self.repo.get_insights()

    async def recompute_model(self) -> LearnedFeedbackModel:
        events = await self.repo.list_events(limit=5000)
        overrides = await self.repo.list_overrides()
        model = compute_affinities_and_competitiveness(events, overrides=overrides)
        await self.repo.save_model(
            event_count=model.event_count,
            affinities=model.affinities,
            competitiveness=model.competitiveness,
        )
        return model
