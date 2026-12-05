"""Collection run and board run persistence for WaterlooWorks."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from wecanfindintern.waterlooworks.infrastructure.persistence.schema import (
    open_waterlooworks_connection,
    utc_now_iso,
)


class WaterlooWorksRunRepository:
    """Tracks collection runs and per-board progress in SQLite."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def start_run(self, boards: list[dict[str, Any]]) -> str:
        run_id = str(uuid4())
        now = utc_now_iso()
        with open_waterlooworks_connection(self.path) as connection:
            connection.execute(
                "INSERT INTO waterlooworks_runs(id, status, started_at) "
                "VALUES (?, 'collecting', ?)",
                (run_id, now),
            )
            connection.executemany(
                """
                INSERT INTO waterlooworks_board_runs(run_id, board, status)
                VALUES (?, ?, 'pending')
                """,
                [(run_id, board["name"]) for board in boards],
            )
        return run_id

    def mark_board_collecting(self, run_id: str, board: str) -> None:
        with open_waterlooworks_connection(self.path) as connection:
            connection.execute(
                """
                UPDATE waterlooworks_board_runs
                SET status='collecting', started_at=?, error=NULL
                WHERE run_id=? AND board=?
                """,
                (utc_now_iso(), run_id, board),
            )

    def mark_board_failed(self, run_id: str, board: str, error: str) -> None:
        with open_waterlooworks_connection(self.path) as connection:
            connection.execute(
                """
                UPDATE waterlooworks_board_runs
                SET status='failed', finished_at=?, error=?
                WHERE run_id=? AND board=?
                """,
                (utc_now_iso(), error[:1000], run_id, board),
            )

    def mark_board_skipped(self, run_id: str, board: str, reason: str) -> None:
        """Record an account-inaccessible board without failing the whole run."""

        with open_waterlooworks_connection(self.path) as connection:
            connection.execute(
                """
                UPDATE waterlooworks_board_runs
                SET status='skipped', finished_at=?, error=?
                WHERE run_id=? AND board=?
                """,
                (utc_now_iso(), reason[:1000], run_id, board),
            )

    def finish_run(self, run_id: str, error_summary: str | None = None) -> dict[str, Any]:
        with open_waterlooworks_connection(self.path) as connection:
            totals = connection.execute(
                """
                SELECT
                    COALESCE(SUM(posting_success_count), 0) posting_inserted_count,
                    COALESCE(SUM(max(
                        discovered_count - posting_success_count - posting_failed_count,
                        0
                    )), 0) posting_known_count,
                    COALESCE(SUM(posting_failed_count), 0) posting_failed_count,
                    COALESCE(SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END), 0)
                        board_failed_count
                FROM waterlooworks_board_runs WHERE run_id=?
                """,
                (run_id,),
            ).fetchone()
            unique_jobs = connection.execute(
                "SELECT COUNT(*) count FROM waterlooworks_jobs"
            ).fetchone()["count"]
            is_partial = totals["board_failed_count"] or totals["posting_failed_count"]
            status = "partial" if is_partial else "completed"
            connection.execute(
                """
                UPDATE waterlooworks_runs SET
                    status=?, finished_at=?, unique_job_count=?,
                    posting_success_count=?, posting_failed_count=?, board_failed_count=?,
                    error_summary=?
                WHERE id=?
                """,
                (
                    status,
                    utc_now_iso(),
                    unique_jobs,
                    totals["posting_inserted_count"],
                    totals["posting_failed_count"],
                    totals["board_failed_count"],
                    error_summary,
                    run_id,
                ),
            )
        return dict(totals) | {"unique_job_count": unique_jobs, "status": status}

    def fail_run(self, run_id: str, error: str) -> None:
        with open_waterlooworks_connection(self.path) as connection:
            connection.execute(
                """
                UPDATE waterlooworks_runs
                SET status='failed', finished_at=?, error_summary=? WHERE id=?
                """,
                (utc_now_iso(), error[:1000], run_id),
            )

    def latest_run(self) -> dict[str, Any] | None:
        with open_waterlooworks_connection(self.path) as connection:
            run = connection.execute(
                "SELECT * FROM waterlooworks_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if run is None:
                return None
            boards = connection.execute(
                "SELECT * FROM waterlooworks_board_runs WHERE run_id=? ORDER BY rowid",
                (run["id"],),
            ).fetchall()
        return dict(run) | {"boards": [dict(board) for board in boards]}
