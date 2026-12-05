"""Live-PostgreSQL integration tests for the repository layer.

Run with::

    PYTHONPATH=src python -m pytest -m db

Skipped when the default test database is unreachable and no URL is configured.
An explicitly configured database must be reachable. Point ``TEST_DATABASE_URL`` at a disposable
database — the suite initializes the schema and truncates tables between
tests, so never point it at a database with data you care about.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import psycopg
import pytest

from wecanfindintern.config import Settings
from wecanfindintern.db.pool import Database
from wecanfindintern.desktop.schema import initialize_database

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://wecanfindintern:wecanfindintern@127.0.0.1:5432/wecanfindintern_test",
)
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "database" / "schema.sql"

pytestmark = pytest.mark.db


def _database_available(url: str) -> bool:
    try:
        with psycopg.connect(url, connect_timeout=3):
            return True
    except psycopg.OperationalError:
        return False


@pytest.fixture(scope="session")
def event_loop():
    """One session-wide loop: the async pool binds to the loop that opened it."""

    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def database(event_loop):
    if not _database_available(TEST_DATABASE_URL):
        if os.getenv("TEST_DATABASE_URL"):
            pytest.fail("Configured TEST_DATABASE_URL is not reachable", pytrace=False)
        pytest.skip("TEST_DATABASE_URL is not reachable — skipping db integration tests")
    initialize_database(TEST_DATABASE_URL, SCHEMA_PATH)
    database = Database(Settings(database_url=TEST_DATABASE_URL))
    event_loop.run_until_complete(database.open())
    yield database
    event_loop.run_until_complete(database.close())


@pytest.fixture(scope="session")
def run(event_loop):
    """Await a coroutine on the same loop the database pool is bound to."""

    return event_loop.run_until_complete


@pytest.fixture(autouse=True)
def clean_tables(database):
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        connection.execute(
            "TRUNCATE jobs, agent_sessions, agent_audit_log, interview_sessions CASCADE"
        )
        connection.commit()
    yield


def seed_job(
    *,
    title: str = "Software Engineer Intern",
    company: str = "Acme",
    region_code: str = "ON",
    country: str = "CA",
    work_mode: str = "remote",
    description: str = "Build APIs with Python.",
    location_text: str = "Toronto, Ontario, Canada",
) -> str:
    """Insert one minimal job with a plain sync connection; returns its job_id."""

    with psycopg.connect(TEST_DATABASE_URL) as connection:
        row = connection.execute(
            """
            INSERT INTO jobs (
                job_id, title, company_name, location_text, city,
                region_code, country_code, work_mode, description, published_sort_at
            ) VALUES (
                gen_random_uuid(), %s, %s, %s, %s,
                %s, %s, %s, %s, date_trunc('day', now())
            )
            RETURNING job_id
            """,
            (
                title,
                company,
                location_text,
                "Toronto",
                region_code,
                country,
                work_mode,
                description,
            ),
        ).fetchone()
        return str(row[0])
