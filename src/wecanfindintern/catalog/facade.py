"""Public integration facade exposed by the Catalog context to peer contexts."""

from __future__ import annotations

import sqlite3
from uuid import UUID

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.tracker.domain.rules import PublicJobSnapshot


class CatalogFacade:
    """Implements cross-context read ports backed by catalog.sqlite3."""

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
