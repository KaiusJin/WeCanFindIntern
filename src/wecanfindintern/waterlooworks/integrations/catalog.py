"""Read-only integration adapter exposing WaterlooWorks jobs to the Catalog indexer."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from wecanfindintern.waterlooworks.infrastructure.persistence.records import (
    decode_waterlooworks_job,
)
from wecanfindintern.waterlooworks.infrastructure.settings import waterlooworks_database_path


def load_waterloo_jobs_readonly(
    limit: int | None = None, *, path: Path | None = None
) -> list[dict[str, Any]]:
    """Read WaterlooWorks jobs from the local collection SQLite database (read-only)."""

    resolved = (path or waterlooworks_database_path()).expanduser()
    if not resolved.exists():
        return []
    query = """
        SELECT j.*,
               (SELECT json_group_array(board) FROM (
                    SELECT board FROM waterlooworks_job_boards b
                    WHERE b.source_job_id=j.source_job_id
                    ORDER BY board
                )) AS boards
        FROM waterlooworks_jobs j
        ORDER BY j.last_seen_at DESC, j.source_job_id DESC
    """
    parameters: tuple[int, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        parameters = (limit,)
    with sqlite3.connect(f"file:{resolved}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(query, parameters).fetchall()
    return [decode_waterlooworks_job(row) for row in rows]
