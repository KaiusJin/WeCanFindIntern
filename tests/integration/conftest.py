"""Dual-SQLite integration test fixtures for the repository and API layers."""

from __future__ import annotations

import asyncio

import pytest

from wecanfindintern.catalog.features.browse_jobs.queries import invalidate_facets_cache
from wecanfindintern.db.helpers import new_uuid, utc_now_iso
from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.platform.config import Settings
from wecanfindintern.recommendations.vector_cache import vector_matrix_cache

SCHEMA_DIR = DEFAULT_SCHEMA_DIR

pytestmark = pytest.mark.db


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def database(event_loop, tmp_path_factory):
    root = tmp_path_factory.mktemp("wcfi-sqlite-integration")
    settings = Settings(
        user_db_path=root / "user.sqlite3",
        catalog_db_path=root / "catalog.sqlite3",
        schema_dir=SCHEMA_DIR,
    )
    db = Database(settings)
    event_loop.run_until_complete(db.open())
    yield db
    event_loop.run_until_complete(db.close())


@pytest.fixture(scope="session")
def run(event_loop):
    return event_loop.run_until_complete


@pytest.fixture(autouse=True)
def clean_tables(database):
    def _clean_catalog(conn):
        for table in (
            "recommendation_chunk_embeddings",
            "recommendation_chunks",
            "recommendation_document_skills",
            "recommendation_documents",
            "recommendation_index_queue",
            "job_sources",
            "job_skill_tags",
            "job_subcategories",
            "jobs",
            "llm_cache",
        ):
            conn.execute(f"DELETE FROM {table};")
        conn.execute("UPDATE public_job_sync SET version = 0, synced_at = NULL;")
        conn.execute(
            "UPDATE recommendation_corpus_state SET corpus_version = 0, updated_at = ? "
            "WHERE state_key = 'default';",
            (utc_now_iso(),),
        )

    def _clean_user(conn):
        for table in (
            "plan_checkins",
            "plan_tasks",
            "growth_plans",
            "gap_reports",
            "knowledge_chunks",
            "knowledge_page_versions",
            "knowledge_pages",
            "knowledge_skills",
            "knowledge_claims",
            "knowledge_meta",
            "interaction_events",
            "recommendation_requests",
            "career_preferences",
            "feedback_overrides",
            "feedback_models",
            "application_tracker_events",
            "application_tracker",
            "agent_turn_events",
            "agent_turns",
            "agent_workflows",
            "agent_messages",
            "agent_conversation_summaries",
            "agent_sessions",
            "interview_answers",
            "interview_sessions",
            "profile_imports",
            "resume_documents",
            "profile_education",
            "profile_work_experience",
            "profile_projects",
            "profile_skills",
            "profile_certifications",
            "profile_languages",
            "profile_awards",
            "user_profiles",
        ):
            conn.execute(f"DELETE FROM {table};")

    database.catalog.write_sync(_clean_catalog)
    database.user.write_sync(_clean_user)
    invalidate_facets_cache()
    vector_matrix_cache.invalidate()
    yield


def seed_job(
    database: Database,
    *,
    title: str = "Software Engineer Intern",
    company: str = "Acme",
    region_code: str = "ON",
    country: str = "CA",
    work_mode: str = "remote",
    description: str = "Build APIs with Python.",
    location_text: str = "Toronto, Ontario, Canada",
) -> str:
    """Insert one minimal job into catalog.sqlite3; returns its job_id."""

    job_id = new_uuid()
    now = utc_now_iso()
    published = now[:10] + "T00:00:00.000000Z"

    def _insert(conn):
        conn.execute(
            """INSERT INTO jobs (
                job_id, title, company_name, company_normalized, location_text, city,
                region_code, country_code, work_mode, description,
                published_sort_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
            (
                job_id,
                title,
                company,
                company.lower(),
                location_text,
                "Toronto",
                region_code,
                country,
                work_mode,
                description,
                published,
                now,
                now,
            ),
        )

    database.catalog.write_sync(_insert)
    return job_id
