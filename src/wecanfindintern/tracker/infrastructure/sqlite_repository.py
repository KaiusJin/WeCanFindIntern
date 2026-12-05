"""SQLite repository for the Application Tracker bounded context."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from typing import Any
from uuid import UUID

from wecanfindintern.db.helpers import (
    format_date,
    format_dt,
    in_clause,
    new_uuid,
    parse_date,
    parse_dt,
    parse_uuid,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore
from wecanfindintern.domain.salary import format_hourly_salary_text
from wecanfindintern.tracker.domain.rules import (
    PublicJobLookupPort,
    PublicJobSnapshot,
    can_unbookmark_stage,
    compute_response_rate,
    format_external_status_event,
    format_stage_change_event,
    guard_platform_bookmark_update,
    resolve_bookmark_source_type,
    stage_timestamp_column,
)
from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackedApplication,
    TrackedJobState,
    TrackerCreateRequest,
    TrackerEvent,
    TrackerOrigin,
    TrackerStatsResponse,
    TrackerUpdateRequest,
    application_stage_label,
)

APPLICATION_COLUMNS = """
    public_id AS id, job_id, external_job_id, company_name, title, location_text, work_mode,
    job_url, job_description, application_deadline, salary_text, origin_type,
    source_type AS source, stage, external_stage, external_status,
    applied_at, created_at, updated_at
"""

SORT_COLUMNS = {
    "updated": "updated_at",
    "created": "created_at",
    "applied": "applied_at",
    "company": "lower(company_name)",
}
BOOKMARK_CREATED_DETAILS = "Opportunity saved to pipeline"


def _decode_application(row: dict[str, Any]) -> TrackedApplication:
    return TrackedApplication.model_validate(
        {
            **row,
            "id": parse_uuid(row["id"]),
            "job_id": parse_uuid(row["job_id"]),
            "application_deadline": parse_date(row["application_deadline"]),
            "applied_at": parse_dt(row["applied_at"]),
            "created_at": parse_dt(row["created_at"]),
            "updated_at": parse_dt(row["updated_at"]),
        }
    )


def _decode_event(row: dict[str, Any]) -> TrackerEvent:
    return TrackerEvent.model_validate(
        {
            **row,
            "id": parse_uuid(row["id"]),
            "application_id": parse_uuid(row["application_id"]),
            "occurred_at": parse_dt(row["occurred_at"]),
            "created_at": parse_dt(row["created_at"]),
        }
    )


class _CatalogStoreLookupAdapter:
    """Fallback adapter when callers pass catalog_store directly instead of a port."""

    def __init__(self, catalog_store: SqliteStore) -> None:
        self._store = catalog_store

    async def get_bookmark_snapshot(self, job_id: UUID) -> PublicJobSnapshot | None:
        def _read(conn: sqlite3.Connection) -> PublicJobSnapshot | None:
            job = conn.execute(
                """SELECT id, job_id, company_name, title, location_text,
                          work_mode, description, salary_min, salary_max
                FROM jobs WHERE job_id = ?;""",
                (str(job_id),),
            ).fetchone()
            if not job:
                return None
            src = conn.execute(
                """SELECT source, source_url, direct_url
                FROM job_sources WHERE job_id = ? ORDER BY id LIMIT 1;""",
                (job["id"],),
            ).fetchone()
            return PublicJobSnapshot(
                job_id=str(job["job_id"]),
                company_name=job["company_name"] or "Company not specified",
                title=job["title"],
                location_text=job["location_text"],
                work_mode=job["work_mode"],
                description=job["description"],
                salary_min=job["salary_min"],
                salary_max=job["salary_max"],
                job_url=(src["direct_url"] or src["source_url"]) if src else None,
                job_source=src["source"] if src else None,
            )

        return await self._store.read(_read)


class TrackerRepository:
    def __init__(
        self,
        store: SqliteStore,
        *,
        public_job_lookup: PublicJobLookupPort | None = None,
        catalog_store: SqliteStore | None = None,
    ) -> None:
        self.store = store
        self._public_job_lookup: PublicJobLookupPort | None = public_job_lookup or (
            _CatalogStoreLookupAdapter(catalog_store) if catalog_store is not None else None
        )

    @staticmethod
    def _record_bookmark_created_event(
        conn: sqlite3.Connection, application_public_id: str, occurred_at: str, now: str
    ) -> None:
        app_row = conn.execute(
            "SELECT id FROM application_tracker WHERE public_id = ?;",
            (application_public_id,),
        ).fetchone()
        if not app_row:
            return
        exists = conn.execute(
            """SELECT 1 FROM application_tracker_events
            WHERE application_id = ? AND event_type = 'created' LIMIT 1;""",
            (app_row["id"],),
        ).fetchone()
        if exists:
            return
        conn.execute(
            """INSERT INTO application_tracker_events (
                public_id, application_id, event_type, title, details, occurred_at, created_at
            ) VALUES (?, ?, 'created', ?, ?, ?, ?);""",
            (
                new_uuid(),
                app_row["id"],
                application_stage_label(ApplicationStage.INTERESTED),
                BOOKMARK_CREATED_DETAILS,
                occurred_at,
                now,
            ),
        )

    async def _unbookmark(
        self, *, reference_predicate: str, parameters: tuple[Any, ...]
    ) -> tuple[bool, str | None]:
        def _op(conn: sqlite3.Connection) -> tuple[bool, str | None]:
            row = conn.execute(
                f"SELECT id, stage FROM application_tracker WHERE {reference_predicate};",
                parameters,
            ).fetchone()
            if not row:
                return False, None
            if not can_unbookmark_stage(row["stage"]):
                return False, row["stage"]
            conn.execute("DELETE FROM application_tracker WHERE id = ?;", (row["id"],))
            return True, None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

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
        return [_decode_application(row) for row in rows], total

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
        return [_decode_application(row) for row in rows]

    async def get_application(self, public_id: UUID) -> TrackedApplication | None:
        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                f"SELECT {APPLICATION_COLUMNS} FROM application_tracker WHERE public_id = ?;",
                (str(public_id),),
            ).fetchone()

        row = await self.store.read(_read)
        return _decode_application(row) if row else None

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
        return _decode_application(row) if row else None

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
        return _decode_application(row) if row else None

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

    async def create_application(self, req: TrackerCreateRequest) -> TrackedApplication:
        now = utc_now_iso()
        applied_at = format_dt(req.applied_at) or (
            now if req.stage == ApplicationStage.APPLIED else None
        )
        interview_at = now if req.stage == ApplicationStage.INTERVIEW else None
        offer_at = now if req.stage == ApplicationStage.OFFER else None
        rejected_at = now if req.stage == ApplicationStage.REJECTED else None
        stage_key = req.stage.value if req.stage else "interested"
        stage_title = application_stage_label(stage_key)
        public_id = new_uuid()

        def _op(conn: sqlite3.Connection) -> dict[str, Any]:
            row = conn.execute(
                f"""INSERT INTO application_tracker (
                    public_id, company_name, title, location_text, work_mode, job_url,
                    job_description, application_deadline, salary_text, stage, applied_at,
                    interview_at, offer_at, rejected_at, origin_type, source_type,
                    created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                RETURNING id AS internal_id, {APPLICATION_COLUMNS};""",
                (
                    public_id,
                    req.company_name.strip(),
                    req.title.strip(),
                    req.location_text,
                    req.work_mode,
                    req.job_url,
                    req.job_description,
                    format_date(req.application_deadline),
                    req.salary_text,
                    req.stage.value,
                    applied_at,
                    interview_at,
                    offer_at,
                    rejected_at,
                    TrackerOrigin.CUSTOM.value,
                    req.source.value,
                    now,
                    now,
                ),
            ).fetchone()
            conn.execute(
                """INSERT INTO application_tracker_events (
                    public_id, application_id, event_type, title, details, occurred_at, created_at
                ) VALUES (?, ?, 'created', ?, ?, ?, ?);""",
                (
                    new_uuid(),
                    row["internal_id"],
                    stage_title,
                    BOOKMARK_CREATED_DETAILS,
                    now,
                    now,
                ),
            )
            return row

        row = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return _decode_application(row)

    async def bookmark_job(self, job_id: UUID) -> TrackedApplication | None:
        """Create or restore one tracker record from a public catalog snapshot."""

        if self._public_job_lookup is None:
            raise RuntimeError("public_job_lookup port is required to bookmark public jobs")
        snapshot = await self._public_job_lookup.get_bookmark_snapshot(job_id)
        if snapshot is None:
            return None

        now = utc_now_iso()
        source_type = resolve_bookmark_source_type(snapshot.job_source)
        salary_text = format_hourly_salary_text(snapshot.salary_min, snapshot.salary_max)

        def _op(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                f"""INSERT INTO application_tracker (
                    public_id, job_id, company_name, title, location_text, work_mode,
                    job_url, job_description, salary_text, origin_type, source_type,
                    stage, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'platform_bookmark', ?, 'interested', ?, ?)
                ON CONFLICT (job_id) WHERE job_id IS NOT NULL DO UPDATE SET
                    company_name = excluded.company_name,
                    title = excluded.title,
                    location_text = excluded.location_text,
                    work_mode = excluded.work_mode,
                    job_url = excluded.job_url,
                    job_description = excluded.job_description,
                    salary_text = excluded.salary_text,
                    origin_type = 'platform_bookmark',
                    source_type = excluded.source_type,
                    archived_at = NULL,
                    updated_at = excluded.updated_at
                RETURNING {APPLICATION_COLUMNS};""",
                (
                    new_uuid(),
                    snapshot.job_id,
                    snapshot.company_name,
                    snapshot.title,
                    snapshot.location_text,
                    snapshot.work_mode,
                    snapshot.job_url,
                    snapshot.description,
                    salary_text,
                    source_type,
                    now,
                    now,
                ),
            ).fetchone()
            if row:
                self._record_bookmark_created_event(conn, row["id"], now, now)
            return row

        row = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return _decode_application(row) if row else None

    async def unbookmark_job(self, job_id: UUID) -> tuple[bool, str | None]:
        return await self._unbookmark(
            reference_predicate="job_id = ?",
            parameters=(str(job_id),),
        )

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
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                f"""INSERT INTO application_tracker (
                    public_id, external_job_id, source_type, company_name, title,
                    location_text, work_mode, job_url, job_description,
                    application_deadline, salary_text, origin_type, stage,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, 'waterloo_work', ?, ?, ?, ?, ?, ?, ?, ?,
                    'platform_bookmark', 'interested', ?, ?
                )
                ON CONFLICT (source_type, external_job_id)
                    WHERE external_job_id IS NOT NULL
                DO UPDATE SET
                    company_name = excluded.company_name,
                    title = excluded.title,
                    location_text = excluded.location_text,
                    work_mode = excluded.work_mode,
                    job_url = excluded.job_url,
                    job_description = excluded.job_description,
                    application_deadline = excluded.application_deadline,
                    salary_text = excluded.salary_text,
                    origin_type = 'platform_bookmark',
                    archived_at = NULL,
                    updated_at = excluded.updated_at
                RETURNING {APPLICATION_COLUMNS};""",
                (
                    new_uuid(),
                    source_job_id,
                    company_name,
                    title,
                    location_text,
                    work_mode,
                    job_url,
                    job_description,
                    format_date(application_deadline),
                    salary_text,
                    now,
                    now,
                ),
            ).fetchone()
            if row:
                self._record_bookmark_created_event(conn, row["id"], now, now)
            return row

        row = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return _decode_application(row) if row else None

    async def unbookmark_waterlooworks_job(
        self, source_job_id: str
    ) -> tuple[bool, str | None]:
        return await self._unbookmark(
            reference_predicate="external_job_id = ? AND source_type = 'waterloo_work'",
            parameters=(source_job_id,),
        )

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
        now = utc_now_iso()
        applied_at = format_dt(submitted_at) or now
        interview_at = now if stage == ApplicationStage.INTERVIEW else None
        offer_at = now if stage == ApplicationStage.OFFER else None
        rejected_at = now if stage == ApplicationStage.REJECTED else None
        stage_title = application_stage_label(stage)
        deadline_str = format_date(application_deadline)

        def _op(conn: sqlite3.Connection) -> dict[str, Any]:
            previous = conn.execute(
                """SELECT id, public_id, stage, external_stage, external_status
                FROM application_tracker
                WHERE source_type = 'waterloo_work' AND external_job_id = ?;""",
                (source_job_id,),
            ).fetchone()
            if previous:
                row = conn.execute(
                    f"""UPDATE application_tracker SET
                        company_name = ?, title = ?, location_text = ?, work_mode = ?,
                        job_url = COALESCE(NULLIF(?, ''), job_url),
                        job_description = COALESCE(NULLIF(?, ''), job_description),
                        application_deadline = COALESCE(?, application_deadline),
                        salary_text = COALESCE(?, salary_text),
                        origin_type = 'platform_bookmark',
                        external_stage = ?, external_status = ?,
                        applied_at = COALESCE(applied_at, ?),
                        updated_at = ?
                    WHERE public_id = ?
                    RETURNING {APPLICATION_COLUMNS};""",
                    (
                        company_name,
                        title,
                        location_text,
                        work_mode,
                        job_url,
                        job_description,
                        deadline_str,
                        salary_text,
                        stage.value,
                        waterlooworks_status,
                        applied_at,
                        now,
                        previous["public_id"],
                    ),
                ).fetchone()
                if previous["external_status"] != waterlooworks_status:
                    evt_title, evt_details = format_external_status_event(
                        previous["external_status"], waterlooworks_status
                    )
                    conn.execute(
                        """INSERT INTO application_tracker_events(
                            public_id, application_id, event_type, title, details,
                            occurred_at, created_at
                        ) VALUES (?, ?, 'external_status', ?, ?, ?, ?);""",
                        (new_uuid(), previous["id"], evt_title, evt_details, now, now),
                    )
                return row

            row = conn.execute(
                f"""INSERT INTO application_tracker(
                    public_id, external_job_id, source_type, company_name, title,
                    location_text, work_mode, job_url, job_description,
                    application_deadline, salary_text, origin_type, stage,
                    external_stage, external_status,
                    applied_at, interview_at, offer_at, rejected_at,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, 'waterloo_work', ?, ?, ?, ?, ?, ?, ?, ?,
                    'platform_bookmark', ?, ?, ?, ?, ?, ?, ?, ?, ?
                ) RETURNING id AS internal_id, {APPLICATION_COLUMNS};""",
                (
                    new_uuid(),
                    source_job_id,
                    company_name,
                    title,
                    location_text,
                    work_mode,
                    job_url,
                    job_description,
                    deadline_str,
                    salary_text,
                    stage.value,
                    stage.value,
                    waterlooworks_status,
                    applied_at,
                    interview_at,
                    offer_at,
                    rejected_at,
                    now,
                    now,
                ),
            ).fetchone()
            conn.execute(
                """INSERT INTO application_tracker_events(
                    public_id, application_id, event_type, title, details,
                    occurred_at, created_at
                ) VALUES (?, ?, 'created', ?, ?, ?, ?);""",
                (
                    new_uuid(),
                    row["internal_id"],
                    stage_title,
                    f"Imported from WaterlooWorks application status: {waterlooworks_status}",
                    applied_at,
                    now,
                ),
            )
            return row

        row = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return _decode_application(row)

    async def update_application(
        self, public_id: UUID, req: TrackerUpdateRequest
    ) -> TrackedApplication | None:
        now = utc_now_iso()
        scalar_fields = (
            "company_name",
            "title",
            "location_text",
            "work_mode",
            "job_url",
            "job_description",
            "application_deadline",
            "salary_text",
            "applied_at",
            "source",
        )

        def _op(conn: sqlite3.Connection) -> dict[str, Any] | None:
            previous = conn.execute(
                "SELECT id, stage, origin_type FROM application_tracker WHERE public_id = ?;",
                (str(public_id),),
            ).fetchone()
            if not previous:
                return None
            guard_platform_bookmark_update(previous["origin_type"], req.model_fields_set)

            updates: list[str] = ["updated_at = ?"]
            params: list[Any] = [now]
            for field in scalar_fields:
                value = getattr(req, field)
                if field in req.model_fields_set:
                    column = "source_type" if field == "source" else field
                    updates.append(f"{column} = ?")
                    if field == "source" and value is not None:
                        value = value.value
                    elif field == "application_deadline":
                        value = format_date(value)
                    elif field == "applied_at":
                        value = format_dt(value)
                    elif field in {"company_name", "title"} and value:
                        value = value.strip()
                    params.append(value)

            if req.stage is not None:
                updates.append("stage = ?")
                params.append(req.stage.value)
                timestamp_field = stage_timestamp_column(req.stage)
                if timestamp_field and timestamp_field not in req.model_fields_set:
                    updates.append(f"{timestamp_field} = COALESCE({timestamp_field}, ?)")
                    params.append(now)

            params.append(str(public_id))
            row = conn.execute(
                f"""UPDATE application_tracker SET {", ".join(updates)}
                WHERE public_id = ? RETURNING {APPLICATION_COLUMNS};""",
                params,
            ).fetchone()
            if req.stage is not None and previous["stage"] != req.stage.value:
                evt_title, evt_details = format_stage_change_event(previous["stage"], req.stage)
                occurred = now
                if req.stage == ApplicationStage.APPLIED and req.applied_at:
                    occurred = format_dt(req.applied_at) or now
                conn.execute(
                    """INSERT INTO application_tracker_events (
                        public_id, application_id, event_type, title, details,
                        occurred_at, created_at
                    ) VALUES (?, ?, 'stage_change', ?, ?, ?, ?);""",
                    (new_uuid(), previous["id"], evt_title, evt_details, occurred, now),
                )
            return row

        row = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return _decode_application(row) if row else None

    async def bulk_update(
        self,
        ids: list[UUID],
        *,
        stage: ApplicationStage | None = None,
    ) -> int:
        if not ids:
            return 0
        now = utc_now_iso()
        id_strs = [str(item) for item in ids]
        clause, id_params = in_clause(id_strs)

        def _op(conn: sqlite3.Connection) -> int:
            if stage is not None:
                existing = conn.execute(
                    f"""SELECT id, stage FROM application_tracker
                    WHERE public_id IN {clause} AND stage IS NOT ?;""",
                    [*id_params, stage.value],
                ).fetchall()
                if existing:
                    event_rows = []
                    for item in existing:
                        evt_title, evt_details = format_stage_change_event(item["stage"], stage)
                        event_rows.append(
                            (new_uuid(), item["id"], evt_title, evt_details, now, now)
                        )
                    conn.executemany(
                        """INSERT INTO application_tracker_events (
                            public_id, application_id, event_type, title, details,
                            occurred_at, created_at
                        ) VALUES (?, ?, 'stage_change', ?, ?, ?, ?);""",
                        event_rows,
                    )
            updates = ["updated_at = ?"]
            params: list[Any] = [now]
            if stage is not None:
                updates.append("stage = ?")
                params.append(stage.value)
                timestamp_field = stage_timestamp_column(stage)
                if timestamp_field:
                    updates.append(f"{timestamp_field} = COALESCE({timestamp_field}, ?)")
                    params.append(now)
            where = f"public_id IN {clause}"
            params.extend(id_params)
            if stage is not None:
                where += " AND stage IS NOT ?"
                params.append(stage.value)
            cur = conn.execute(
                f"UPDATE application_tracker SET {', '.join(updates)} WHERE {where};",
                params,
            )
            return cur.rowcount or 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def bulk_delete(self, ids: list[UUID]) -> int:
        if not ids:
            return 0
        clause, params = in_clause([str(item) for item in ids])

        def _op(conn: sqlite3.Connection) -> int:
            cur = conn.execute(
                f"DELETE FROM application_tracker WHERE public_id IN {clause};",
                params,
            )
            return cur.rowcount or 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def delete_application(self, public_id: UUID) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM application_tracker WHERE public_id = ?;",
                (str(public_id),),
            )
            return (cur.rowcount or 0) > 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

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

    async def list_events(self, public_id: UUID) -> list[TrackerEvent]:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            app_row = conn.execute(
                "SELECT id, stage, created_at FROM application_tracker WHERE public_id = ?;",
                (str(public_id),),
            ).fetchone()
            if app_row is not None:
                has_event = conn.execute(
                    "SELECT 1 FROM application_tracker_events WHERE application_id = ? LIMIT 1;",
                    (app_row["id"],),
                ).fetchone()
                if not has_event:
                    conn.execute(
                        """INSERT INTO application_tracker_events (
                            public_id, application_id, event_type, title, details,
                            occurred_at, created_at
                        ) VALUES (?, ?, 'created', ?, ?, ?, ?);""",
                        (
                            new_uuid(),
                            app_row["id"],
                            application_stage_label(app_row["stage"]),
                            BOOKMARK_CREATED_DETAILS,
                            app_row["created_at"] or now,
                            now,
                        ),
                    )
            return conn.execute(
                """SELECT e.public_id AS id, a.public_id AS application_id, e.event_type,
                    e.title, e.details, e.occurred_at, e.created_at
                FROM application_tracker_events e
                JOIN application_tracker a ON a.id = e.application_id
                WHERE a.public_id = ?
                ORDER BY e.occurred_at DESC, e.id DESC;""",
                (str(public_id),),
            ).fetchall()

        rows = await self.store.write(_op, priority=WRITE_PRIORITY_USER)
        return [_decode_event(row) for row in rows]
