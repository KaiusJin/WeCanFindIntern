"""Schema definition and WAL connection setup for WaterlooWorks SQLite."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from wecanfindintern.db.sqlite import configure_sqlite_connection

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS waterlooworks_runs (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    unique_job_count INTEGER NOT NULL DEFAULT 0,
    posting_success_count INTEGER NOT NULL DEFAULT 0,
    posting_failed_count INTEGER NOT NULL DEFAULT 0,
    board_failed_count INTEGER NOT NULL DEFAULT 0,
    error_summary TEXT
);

CREATE TABLE IF NOT EXISTS waterlooworks_board_runs (
    run_id TEXT NOT NULL REFERENCES waterlooworks_runs(id) ON DELETE CASCADE,
    board TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    discovered_count INTEGER NOT NULL DEFAULT 0,
    posting_success_count INTEGER NOT NULL DEFAULT 0,
    posting_failed_count INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    PRIMARY KEY (run_id, board)
);

CREATE TABLE IF NOT EXISTS waterlooworks_jobs (
    source_job_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    organization TEXT,
    division TEXT,
    location_text TEXT,
    city TEXT,
    province TEXT,
    country TEXT,
    work_mode TEXT NOT NULL DEFAULT 'unknown',
    salary_min TEXT,
    salary_max TEXT,
    salary_interval TEXT,
    salary_currency TEXT,
    date_posted TEXT,
    application_deadline TEXT,
    application_url TEXT,
    application_delivery TEXT,
    application_documents TEXT,
    source_url TEXT NOT NULL,
    description TEXT,
    skill_tags TEXT NOT NULL DEFAULT '[]',
    opportunity_type TEXT,
    schedule_types TEXT NOT NULL DEFAULT '[]',
    primary_schedule_type TEXT,
    job_category TEXT,
    job_subcategories TEXT NOT NULL DEFAULT '[]',
    requirement_tags TEXT NOT NULL DEFAULT '[]',
    display_tags TEXT NOT NULL DEFAULT '[]',
    classification_version INTEGER NOT NULL DEFAULT 0,
    raw_payload TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS waterlooworks_job_boards (
    source_job_id TEXT NOT NULL REFERENCES waterlooworks_jobs(source_job_id) ON DELETE CASCADE,
    board TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (source_job_id, board)
);

CREATE TABLE IF NOT EXISTS waterlooworks_applications (
    source_job_id TEXT PRIMARY KEY
        REFERENCES waterlooworks_jobs(source_job_id) ON DELETE CASCADE,
    term TEXT,
    app_status TEXT NOT NULL,
    job_status TEXT,
    openings TEXT,
    application_deadline TEXT,
    submitted_at TEXT,
    submitted_by TEXT,
    raw_payload TEXT NOT NULL,
    synced_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ww_jobs_last_seen
    ON waterlooworks_jobs(last_seen_at DESC, source_job_id DESC);
CREATE INDEX IF NOT EXISTS idx_ww_jobs_organization
    ON waterlooworks_jobs(organization, title);
CREATE INDEX IF NOT EXISTS idx_ww_job_boards_board
    ON waterlooworks_job_boards(board, source_job_id);
CREATE INDEX IF NOT EXISTS idx_ww_board_runs_run
    ON waterlooworks_board_runs(run_id, board);
CREATE INDEX IF NOT EXISTS idx_ww_applications_status
    ON waterlooworks_applications(app_status, submitted_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS waterlooworks_jobs_fts USING fts5(
    source_job_id,
    title,
    organization,
    location_text,
    skill_tags,
    description,
    content='waterlooworks_jobs',
    content_rowid='rowid',
    tokenize="porter unicode61 tokenchars '+#.'"
);

CREATE VIRTUAL TABLE IF NOT EXISTS waterlooworks_jobs_fts_vocab
    USING fts5vocab(waterlooworks_jobs_fts, row);

CREATE TRIGGER IF NOT EXISTS trg_ww_jobs_fts_ai AFTER INSERT ON waterlooworks_jobs BEGIN
    INSERT INTO waterlooworks_jobs_fts(
        rowid, source_job_id, title, organization, location_text, skill_tags, description
    ) VALUES (
        new.rowid,
        COALESCE(new.source_job_id, ''),
        COALESCE(new.title, ''),
        COALESCE(new.organization, ''),
        COALESCE(new.location_text, ''),
        COALESCE(new.skill_tags, ''),
        COALESCE(new.description, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_ww_jobs_fts_ad AFTER DELETE ON waterlooworks_jobs BEGIN
    INSERT INTO waterlooworks_jobs_fts(
        waterlooworks_jobs_fts, rowid, source_job_id, title, organization,
        location_text, skill_tags, description
    ) VALUES (
        'delete',
        old.rowid,
        COALESCE(old.source_job_id, ''),
        COALESCE(old.title, ''),
        COALESCE(old.organization, ''),
        COALESCE(old.location_text, ''),
        COALESCE(old.skill_tags, ''),
        COALESCE(old.description, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_ww_jobs_fts_au
AFTER UPDATE OF source_job_id, title, organization, location_text, skill_tags, description
ON waterlooworks_jobs BEGIN
    INSERT INTO waterlooworks_jobs_fts(
        waterlooworks_jobs_fts, rowid, source_job_id, title, organization,
        location_text, skill_tags, description
    ) VALUES (
        'delete',
        old.rowid,
        COALESCE(old.source_job_id, ''),
        COALESCE(old.title, ''),
        COALESCE(old.organization, ''),
        COALESCE(old.location_text, ''),
        COALESCE(old.skill_tags, ''),
        COALESCE(old.description, '')
    );
    INSERT INTO waterlooworks_jobs_fts(
        rowid, source_job_id, title, organization, location_text, skill_tags, description
    ) VALUES (
        new.rowid,
        COALESCE(new.source_job_id, ''),
        COALESCE(new.title, ''),
        COALESCE(new.organization, ''),
        COALESCE(new.location_text, ''),
        COALESCE(new.skill_tags, ''),
        COALESCE(new.description, '')
    );
END;
"""


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def open_waterlooworks_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=30)
    configure_sqlite_connection(
        connection,
        read_only=False,
        busy_timeout_ms=30000,
        row_factory=sqlite3.Row,
    )
    return connection


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)

