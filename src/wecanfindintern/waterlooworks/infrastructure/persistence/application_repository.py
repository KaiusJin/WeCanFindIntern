"""Submitted-application persistence for WaterlooWorks."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from wecanfindintern.waterlooworks.domain.text import optional_waterlooworks_text
from wecanfindintern.waterlooworks.infrastructure.persistence.job_repository import (
    build_storage_record,
    insert_job_record,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.records import (
    decode_waterlooworks_job,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.schema import (
    open_waterlooworks_connection,
    utc_now_iso,
)


class WaterlooWorksApplicationRepository:
    """Persists synced WaterlooWorks application records."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def store_applications(
        self, raw_applications: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], dict[str, int], list[str]]:
        """Upsert submitted applications and create missing WaterlooWorks jobs."""

        stored: list[dict[str, Any]] = []
        counts = {"stored": 0, "new_jobs": 0, "detail_failures": 0, "failed": 0}
        errors: list[str] = []
        now = utc_now_iso()
        with open_waterlooworks_connection(self.path) as connection:
            for raw in raw_applications:
                source_job_id = optional_waterlooworks_text(raw.get("id"))
                title = optional_waterlooworks_text(raw.get("title"))
                application = raw.get("applicationRecord") or {}
                app_status = optional_waterlooworks_text(application.get("appStatus"))
                if not source_job_id or not title or not app_status:
                    counts["failed"] += 1
                    errors.append(
                        f"{source_job_id or 'unknown'}: missing Job ID, title, or status"
                    )
                    continue
                try:
                    existing = connection.execute(
                        "SELECT 1 FROM waterlooworks_jobs WHERE source_job_id=?",
                        (source_job_id,),
                    ).fetchone()
                    if existing is None:
                        record = build_storage_record(raw)
                        insert_job_record(connection, record)
                        counts["new_jobs"] += 1
                    else:
                        connection.execute(
                            "UPDATE waterlooworks_jobs SET last_seen_at=? WHERE source_job_id=?",
                            (now, source_job_id),
                        )
                    connection.execute(
                        """
                        INSERT INTO waterlooworks_applications(
                            source_job_id, term, app_status, job_status, openings,
                            application_deadline, submitted_at, submitted_by,
                            raw_payload, synced_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(source_job_id) DO UPDATE SET
                            term=excluded.term,
                            app_status=excluded.app_status,
                            job_status=excluded.job_status,
                            openings=excluded.openings,
                            application_deadline=excluded.application_deadline,
                            submitted_at=excluded.submitted_at,
                            submitted_by=excluded.submitted_by,
                            raw_payload=excluded.raw_payload,
                            synced_at=excluded.synced_at
                        """,
                        (
                            source_job_id,
                            optional_waterlooworks_text(application.get("term")),
                            app_status,
                            optional_waterlooworks_text(application.get("jobStatus")),
                            optional_waterlooworks_text(application.get("openings")),
                            optional_waterlooworks_text(application.get("applicationDeadline")),
                            optional_waterlooworks_text(application.get("submittedAt")),
                            optional_waterlooworks_text(application.get("submittedBy")),
                            json.dumps(raw, ensure_ascii=False, sort_keys=True),
                            now,
                        ),
                    )
                    if raw.get("detailError"):
                        counts["detail_failures"] += 1
                    counts["stored"] += 1
                    job = self._application_sync_record(connection, source_job_id)
                    if job:
                        stored.append(job)
                except (KeyError, TypeError, ValueError, sqlite3.Error) as error:
                    counts["failed"] += 1
                    errors.append(f"{source_job_id}: {error}")
        return stored, counts, errors

    @staticmethod
    def _application_sync_record(
        connection: sqlite3.Connection, source_job_id: str
    ) -> dict[str, Any] | None:
        row = connection.execute(
            """
            SELECT j.*,
                   a.term AS application_term,
                   a.app_status AS application_status,
                   a.job_status AS application_job_status,
                   a.openings AS application_openings,
                   a.submitted_at AS application_submitted_at,
                   a.submitted_by AS application_submitted_by,
                   a.application_deadline AS submitted_application_deadline
            FROM waterlooworks_jobs j
            JOIN waterlooworks_applications a USING (source_job_id)
            WHERE j.source_job_id=?
            """,
            (source_job_id,),
        ).fetchone()
        return decode_waterlooworks_job(row) if row else None

    def count_applications(self) -> int:
        with open_waterlooworks_connection(self.path) as connection:
            row = connection.execute(
                "SELECT COUNT(*) count FROM waterlooworks_applications"
            ).fetchone()
        return int(row["count"])

    def latest_application_sync_at(self) -> str | None:
        """Return the most recent submitted-application import timestamp."""

        with open_waterlooworks_connection(self.path) as connection:
            row = connection.execute(
                "SELECT MAX(synced_at) AS synced_at FROM waterlooworks_applications"
            ).fetchone()
        return row["synced_at"] if row and row["synced_at"] else None
