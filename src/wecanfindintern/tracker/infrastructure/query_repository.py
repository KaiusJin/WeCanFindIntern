"""Read-only CQRS query repository for the Application Tracker bounded context."""

from __future__ import annotations

import sqlite3
from typing import Any
from uuid import UUID

from wecanfindintern.db.helpers import parse_uuid
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.tracker.domain.rules import compute_response_rate
from wecanfindintern.tracker.infrastructure.mappers import (
    APPLICATION_COLUMNS,
    decode_application,
)
from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackedApplication,
    TrackedJobState,
    TrackerStatsResponse,
)

SORT_COLUMNS = {
    "updated": "updated_at",
    "created": "created_at",
    "applied": "applied_at",
    "company": "lower(company_name)",
}


class TrackerQueryRepository:
    """Handles all read-only queries, projections, exports, and pipeline stats."""

    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    @staticmethod
    def _list_where(
        *,
        query: str | None = None,
        stage: ApplicationStage | None = None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = ["archived_at IS NULL"]
        params: list[Any] = []
        if query:
            clauses.append(
                "(lower(company_name) LIKE ? OR lower(title) LIKE ? "
                "OR lower(coalesce(location_text, '')) LIKE ?)"
            )
            term = f"%{query.strip().lower()}%"
            params.extend([term] * 3)
        if stage:
            clauses.append("stage = ?")
            params.append(stage.value)
        return (" WHERE " + " AND ".join(clauses) if clauses else "", params)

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
        where, params = self._list_where(query=query, stage=stage)
        sort_column = SORT_COLUMNS.get(sort, SORT_COLUMNS["updated"])
        sort_direction = "ASC" if direction == "asc" else "DESC"
        offset = (page - 1) * page_size
        list_query = f"""
            SELECT {APPLICATION_COLUMNS} FROM application_tracker {where}
            ORDER BY {sort_column} IS NULL ASC, {sort_column} {sort_direction}, public_id ASC
            LIMIT ? OFFSET ?;
        """
        count_query = f"SELECT count(*) AS total FROM application_tracker {where};"

        def _read(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], int]:
            count_row = conn.execute(count_query, params).fetchone() or {}
            rows = conn.execute(list_query, [*params, page_size, offset]).fetchall()
            return rows, int(count_row.get("total", 0))

        rows, total = await self.store.read(_read)
        return [decode_application(row) for row in rows], total

    async def list_all_for_export(
        self,
        *,
        query: str | None = None,
        stage: ApplicationStage | None = None,
    ) -> list[TrackedApplication]:
        where, params = self._list_where(query=query, stage=stage)
        sql = f"""
            SELECT {APPLICATION_COLUMNS} FROM application_tracker {where}
            ORDER BY updated_at DESC, public_id;
        """

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(sql, params).fetchall()

        rows = await self.store.read(_read)
        return [decode_application(row) for row in rows]

    async def get_application(self, public_id: UUID) -> TrackedApplication | None:
        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                f"SELECT {APPLICATION_COLUMNS} FROM application_tracker WHERE public_id = ?;",
                (str(public_id),),
            ).fetchone()

        row = await self.store.read(_read)
        return decode_application(row) if row else None

    async def get_application_for_public_job(
        self, job_id: UUID
    ) -> TrackedApplication | None:
        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                f"""SELECT {APPLICATION_COLUMNS} FROM application_tracker
                WHERE job_id = ? AND archived_at IS NULL;""",
                (str(job_id),),
            ).fetchone()

        row = await self.store.read(_read)
        return decode_application(row) if row else None

    async def get_application_for_external_job(
        self, source: str, external_job_id: str
    ) -> TrackedApplication | None:
        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                f"""SELECT {APPLICATION_COLUMNS} FROM application_tracker
                WHERE source_type = ? AND external_job_id = ?
                  AND archived_at IS NULL;""",
                (source, external_job_id),
            ).fetchone()

        row = await self.store.read(_read)
        return decode_application(row) if row else None

    async def list_tracked_job_states(self) -> list[TrackedJobState]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """SELECT job_id, public_id AS application_id, stage
                FROM application_tracker
                WHERE job_id IS NOT NULL AND archived_at IS NULL;"""
            ).fetchall()

        rows = await self.store.read(_read)
        return [
            TrackedJobState.model_validate(
                {
                    "job_id": parse_uuid(row["job_id"]),
                    "application_id": parse_uuid(row["application_id"]),
                    "stage": row["stage"],
                }
            )
            for row in rows
        ]

    async def list_tracked_external_states(self) -> list[dict[str, Any]]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """SELECT source_type AS source, external_job_id,
                          public_id AS application_id, stage
                FROM application_tracker
                WHERE external_job_id IS NOT NULL AND archived_at IS NULL;"""
            ).fetchall()

        rows = await self.store.read(_read)
        return [
            {
                "source": row["source"],
                "external_job_id": row["external_job_id"],
                "application_id": parse_uuid(row["application_id"]),
                "stage": row["stage"],
            }
            for row in rows
        ]

    async def get_stats(self) -> TrackerStatsResponse:
        query = """
            SELECT
                count(*) FILTER (WHERE archived_at IS NULL) AS total,
                count(*) FILTER (WHERE stage = 'interested' AND archived_at IS NULL) AS interested,
                count(*) FILTER (WHERE stage = 'applied' AND archived_at IS NULL) AS applied,
                count(*) FILTER (WHERE stage = 'interview' AND archived_at IS NULL) AS interview,
                count(*) FILTER (WHERE stage = 'offer' AND archived_at IS NULL) AS offer,
                count(*) FILTER (WHERE stage = 'rejected' AND archived_at IS NULL) AS rejected,
                count(*) FILTER (
                    WHERE archived_at IS NULL
                      AND (
                          stage <> 'interested'
                          OR applied_at IS NOT NULL
                          OR interview_at IS NOT NULL
                          OR offer_at IS NOT NULL
                      )
                ) AS submitted,
                count(*) FILTER (
                    WHERE archived_at IS NULL
                      AND (interview_at IS NOT NULL OR offer_at IS NOT NULL)
                ) AS responded
            FROM application_tracker;
        """

        def _read(conn: sqlite3.Connection) -> dict[str, Any]:
            return conn.execute(query).fetchone() or {}

        row = await self.store.read(_read)
        responded = int(row.get("responded", 0))
        submitted = int(row.get("submitted", 0))
        return TrackerStatsResponse(
            total=int(row.get("total", 0)),
            interested_count=int(row.get("interested", 0)),
            applied_count=int(row.get("applied", 0)),
            interview_count=int(row.get("interview", 0)),
            offer_count=int(row.get("offer", 0)),
            rejected_count=int(row.get("rejected", 0)),
            response_rate_percent=compute_response_rate(responded, submitted),
        )
