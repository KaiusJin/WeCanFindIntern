"""Facade SQLite repository composing CQRS query and command repositories."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.tracker.domain.rules import PublicJobLookupPort
from wecanfindintern.tracker.infrastructure.command_repository import (
    TrackerCommandRepository,
)
from wecanfindintern.tracker.infrastructure.mappers import (
    APPLICATION_COLUMNS,
    BOOKMARK_CREATED_DETAILS,
)
from wecanfindintern.tracker.infrastructure.query_repository import (
    SORT_COLUMNS,
    TrackerQueryRepository,
)

__all__ = [
    "APPLICATION_COLUMNS",
    "BOOKMARK_CREATED_DETAILS",
    "SORT_COLUMNS",
    "TrackerCommandRepository",
    "TrackerQueryRepository",
    "TrackerRepository",
]
from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackedApplication,
    TrackedJobState,
    TrackerCreateRequest,
    TrackerEvent,
    TrackerStatsResponse,
    TrackerUpdateRequest,
)


class TrackerRepository:
    """Unified Tracker repository facade backed by CQRS query and command repos."""

    _list_where = staticmethod(TrackerQueryRepository._list_where)

    def __init__(
        self,
        store: SqliteStore,
        *,
        public_job_lookup: PublicJobLookupPort | None = None,
        catalog_store: SqliteStore | None = None,
    ) -> None:
        self.store = store
        self.queries = TrackerQueryRepository(store)
        self.commands = TrackerCommandRepository(
            store,
            public_job_lookup=public_job_lookup,
            catalog_store=catalog_store,
        )

    async def list_applications(
        self,
        *,
        query: str | None = None,
        stage: ApplicationStage | None = None,
        sort: str = "updated",
        direction: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[TrackedApplication], int]:
        return await self.queries.list_applications(
            query=query,
            stage=stage,
            sort=sort,
            direction=direction,
            page=page,
            page_size=page_size,
        )

    async def list_all_for_export(
        self,
        *,
        query: str | None = None,
        stage: ApplicationStage | None = None,
    ) -> list[TrackedApplication]:
        return await self.queries.list_all_for_export(query=query, stage=stage)

    async def get_application(self, public_id: UUID) -> TrackedApplication | None:
        return await self.queries.get_application(public_id)

    async def get_application_for_public_job(
        self, job_id: UUID
    ) -> TrackedApplication | None:
        return await self.queries.get_application_for_public_job(job_id)

    async def get_application_for_external_job(
        self, source: str, external_job_id: str
    ) -> TrackedApplication | None:
        return await self.queries.get_application_for_external_job(source, external_job_id)

    async def list_tracked_job_states(self) -> list[TrackedJobState]:
        return await self.queries.list_tracked_job_states()

    async def list_tracked_external_states(self) -> list[dict[str, Any]]:
        return await self.queries.list_tracked_external_states()

    async def get_stats(self) -> TrackerStatsResponse:
        return await self.queries.get_stats()

    async def create_application(self, req: TrackerCreateRequest) -> TrackedApplication:
        return await self.commands.create_application(req)

    async def bookmark_job(self, job_id: UUID) -> TrackedApplication | None:
        return await self.commands.bookmark_job(job_id)

    async def unbookmark_job(self, job_id: UUID) -> tuple[bool, str | None]:
        return await self.commands.unbookmark_job(job_id)

    async def bookmark_waterlooworks_job(
        self,
        *,
        source_job_id: str,
        company_name: str,
        title: str,
        location_text: str | None = None,
        work_mode: str | None = None,
        job_url: str | None = None,
        job_description: str | None = None,
        application_deadline: date | None = None,
        salary_text: str | None = None,
    ) -> TrackedApplication | None:
        return await self.commands.bookmark_waterlooworks_job(
            source_job_id=source_job_id,
            company_name=company_name,
            title=title,
            location_text=location_text,
            work_mode=work_mode,
            job_url=job_url,
            job_description=job_description,
            application_deadline=application_deadline,
            salary_text=salary_text,
        )

    async def unbookmark_waterlooworks_job(
        self, source_job_id: str
    ) -> tuple[bool, str | None]:
        return await self.commands.unbookmark_waterlooworks_job(source_job_id)

    async def sync_waterlooworks_application(
        self,
        *,
        source_job_id: str,
        company_name: str,
        title: str,
        stage: ApplicationStage,
        waterlooworks_status: str,
        submitted_at: datetime | None = None,
        location_text: str | None = None,
        work_mode: str | None = None,
        job_url: str | None = None,
        job_description: str | None = None,
        application_deadline: date | None = None,
        salary_text: str | None = None,
    ) -> TrackedApplication:
        return await self.commands.sync_waterlooworks_application(
            source_job_id=source_job_id,
            company_name=company_name,
            title=title,
            stage=stage,
            waterlooworks_status=waterlooworks_status,
            submitted_at=submitted_at,
            location_text=location_text,
            work_mode=work_mode,
            job_url=job_url,
            job_description=job_description,
            application_deadline=application_deadline,
            salary_text=salary_text,
        )

    async def update_application(
        self, public_id: UUID, req: TrackerUpdateRequest
    ) -> TrackedApplication | None:
        return await self.commands.update_application(public_id, req)

    async def bulk_update(
        self,
        ids: list[UUID],
        *,
        stage: ApplicationStage | None = None,
    ) -> int:
        return await self.commands.bulk_update(ids, stage=stage)

    async def bulk_delete(self, ids: list[UUID]) -> int:
        return await self.commands.bulk_delete(ids)

    async def delete_application(self, public_id: UUID) -> bool:
        return await self.commands.delete_application(public_id)

    async def list_events(self, public_id: UUID) -> list[TrackerEvent]:
        return await self.commands.list_events(public_id)
