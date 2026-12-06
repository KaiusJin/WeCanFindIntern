"""Facade SQLite repository composing WaterlooWorks run, job, and application repositories."""

from __future__ import annotations

import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from wecanfindintern.waterlooworks.infrastructure.persistence.application_repository import (
    WaterlooWorksApplicationRepository,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.job_repository import (
    INSERT_WATERLOOWORKS_JOB_SQL,
    WaterlooWorksJobRepository,
    build_storage_record,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.run_repository import (
    WaterlooWorksRunRepository,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.schema import (
    SCHEMA,
    ensure_schema,
    open_waterlooworks_connection,
)

_storage_record = build_storage_record

__all__ = [
    "INSERT_WATERLOOWORKS_JOB_SQL",
    "SCHEMA",
    "WaterlooWorksApplicationRepository",
    "WaterlooWorksJobRepository",
    "WaterlooWorksRepository",
    "WaterlooWorksRunRepository",
]


class WaterlooWorksRepository:
    """Synchronous SQLite repository facade; callers run methods in a worker thread."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            ensure_schema(connection)
        self.runs = WaterlooWorksRunRepository(path)
        self.jobs = WaterlooWorksJobRepository(path)
        self.applications = WaterlooWorksApplicationRepository(path)

    def _connect(self) -> sqlite3.Connection:
        return open_waterlooworks_connection(self.path)

    def start_run(self, boards: list[dict[str, Any]]) -> str:
        return self.runs.start_run(boards)

    def mark_board_collecting(self, run_id: str, board: str) -> None:
        self.runs.mark_board_collecting(run_id, board)

    def mark_board_failed(self, run_id: str, board: str, error: str) -> None:
        self.runs.mark_board_failed(run_id, board, error)

    def mark_board_skipped(self, run_id: str, board: str, reason: str) -> None:
        self.runs.mark_board_skipped(run_id, board, reason)

    def finish_run(self, run_id: str, error_summary: str | None = None) -> dict[str, Any]:
        return self.runs.finish_run(run_id, error_summary=error_summary)

    def fail_run(self, run_id: str, error: str) -> None:
        self.runs.fail_run(run_id, error)

    def latest_run(self) -> dict[str, Any] | None:
        return self.runs.latest_run()

    def store_board_postings(
        self,
        run_id: str,
        board: str,
        raw_jobs: list[dict[str, Any]],
    ) -> tuple[Counter[str], list[str]]:
        return self.jobs.store_board_postings(run_id, board, raw_jobs)

    def count_jobs(self) -> int:
        return self.jobs.count_jobs()

    def count_jobs_by_board(self) -> dict[str, int]:
        return self.jobs.count_jobs_by_board()

    def known_job_ids(self) -> set[str]:
        return self.jobs.known_job_ids()

    def list_jobs(self, **kwargs: Any) -> dict[str, Any]:
        return self.jobs.list_jobs(**kwargs)

    def get_job(self, source_job_id: str) -> dict[str, Any] | None:
        return self.jobs.get_job(source_job_id)

    def count_source_ids(self, source_job_ids: list[str]) -> int:
        return self.jobs.count_source_ids(source_job_ids)

    def latest_job_update_at(self) -> str | None:
        return self.jobs.latest_job_update_at()

    def store_applications(
        self, raw_applications: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], dict[str, int], list[str]]:
        return self.applications.store_applications(raw_applications)

    def count_applications(self) -> int:
        return self.applications.count_applications()

    def latest_application_sync_at(self) -> str | None:
        return self.applications.latest_application_sync_at()
