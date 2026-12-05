"""Initialize the dual SQLite desktop databases from their schema files."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR


def initialize_database(
    *,
    user_db_path: Path,
    catalog_db_path: Path,
    schema_dir: Path | None = None,
) -> bool:
    """Ensure user.sqlite3 and catalog.sqlite3 exist with their full schemas."""

    resolved_schema_dir = schema_dir or DEFAULT_SCHEMA_DIR
    created = not user_db_path.exists() or not catalog_db_path.exists()
    for db_path, schema_file in (
        (user_db_path, resolved_schema_dir / "schema_user.sql"),
        (catalog_db_path, resolved_schema_dir / "schema_catalog.sql"),
    ):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, timeout=10.0, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(schema_file.read_text(encoding="utf-8"))
        finally:
            conn.close()
    return created
