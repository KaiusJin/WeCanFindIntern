"""Unit tests for Application Tracker models and SQLite repository."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackedApplication,
    TrackerBulkUpdateRequest,
    TrackerCreateRequest,
    TrackerOrigin,
    TrackerSource,
    TrackerStatsResponse,
    TrackerUpdateRequest,
)
from wecanfindintern.tracker.repository import TrackerRepository

SCHEMA_USER = (DEFAULT_SCHEMA_DIR / "schema_user.sql").read_text(encoding="utf-8")


@pytest.fixture
def user_store(tmp_path: Path):
    store = SqliteStore(tmp_path / "user.sqlite3", name="test-user")
    store.open_sync(schema_sql=SCHEMA_USER)
    try:
        yield store
    finally:
        store.close_sync()


def test_tracker_models():
    item_id = uuid4()
    job_id = uuid4()
    now = datetime.now(UTC)

    app = TrackedApplication(
        id=item_id,
        job_id=job_id,
        company_name="Google",
        title="Software Engineering Intern",
        location_text="Waterloo, ON",
        work_mode="hybrid",
        job_url="https://careers.google.com/jobs/123",
        salary_text="$55/hr",
        stage=ApplicationStage.INTERESTED,
        created_at=now,
        updated_at=now,
    )
    assert app.company_name == "Google"
    assert app.stage == ApplicationStage.INTERESTED


def test_tracker_create_and_update_requests():
    create_req = TrackerCreateRequest(
        company_name="Apple",
        title="iOS Developer Intern",
        stage=ApplicationStage.APPLIED,
    )
    assert create_req.company_name == "Apple"
    assert create_req.stage == ApplicationStage.APPLIED

    update_req = TrackerUpdateRequest(
        stage=ApplicationStage.INTERVIEW,
    )
    assert update_req.stage == ApplicationStage.INTERVIEW


def test_create_custom_application_sql_matches_parameter_count(user_store: SqliteStore):
    repo = TrackerRepository(user_store)
    created = asyncio.run(
        repo.create_application(
            TrackerCreateRequest(
                company_name="Example Corp",
                title="Software Engineer Intern",
                location_text="Toronto, ON",
                work_mode="hybrid",
            )
        )
    )
    assert created.company_name == "Example Corp"
    assert created.stage == ApplicationStage.INTERESTED
    events = asyncio.run(repo.list_events(created.id))
    assert len(events) == 1
    assert events[0].event_type == "created"


def test_tracker_stats():
    stats = TrackerStatsResponse(
        total=10,
        interested_count=3,
        applied_count=4,
        interview_count=2,
        offer_count=1,
        rejected_count=0,
        response_rate_percent=42.9,
    )
    assert stats.total == 10
    assert stats.response_rate_percent == 42.9


def test_tracker_application_exposes_clean_location():
    application = TrackedApplication(
        id=uuid4(),
        company_name="Example Corp",
        title="Software Engineer Intern",
        location_text="Toronto, ON, CA",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    assert application.location_text == "Toronto, Ontario, Canada"


@pytest.mark.parametrize("deleted", [False, True])
def test_public_bookmark_preserves_cloud_location_after_job_deletion(deleted):
    application = TrackedApplication(
        id=uuid4(),
        job_id=None if deleted else uuid4(),
        company_name="Example Corp",
        title="Software Engineer Intern",
        location_text="Remote, CA",
        origin_type=TrackerOrigin.PLATFORM_BOOKMARK,
        source=TrackerSource.LINKEDIN,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    assert application.location_text == "Remote, CA"


def test_waterloo_bookmark_keeps_local_location_formatting():
    application = TrackedApplication(
        id=uuid4(),
        external_job_id="WW-1",
        company_name="Example Corp",
        title="Software Engineer Intern",
        location_text="Toronto, ON, CA",
        origin_type=TrackerOrigin.PLATFORM_BOOKMARK,
        source=TrackerSource.WATERLOO_WORK,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    assert application.location_text == "Toronto, Ontario, Canada"


def test_tracker_v3_fields_and_bulk_contract():
    request = TrackerCreateRequest(
        company_name="OpenAI",
        title="Research Intern",
        source=TrackerSource.OTHER,
    )
    assert request.source == TrackerSource.OTHER

    bulk = TrackerBulkUpdateRequest(
        ids=[uuid4(), uuid4()], stage=ApplicationStage.APPLIED
    )
    assert len(bulk.ids) == 2
    assert bulk.stage == ApplicationStage.APPLIED


def test_tracker_list_filter_sql_and_params_are_bounded():
    where, params = TrackerRepository._list_where(
        query="waterloo",
        stage=ApplicationStage.INTERVIEW,
    )
    assert "archived_at IS NULL" in where
    assert "stage = ?" in where
    assert "attention" not in where
    assert params[-1:] == ["interview"]


def test_unbookmark_job_safe_interested_and_protected_states(user_store: SqliteStore):
    repo = TrackerRepository(user_store)
    job_id_1 = uuid4()
    job_id_2 = uuid4()
    missing_id = uuid4()

    user_store.write_sync(
        lambda c: c.executemany(
            """INSERT INTO application_tracker (
                public_id, job_id, company_name, title, origin_type, source_type,
                stage, created_at, updated_at
            ) VALUES (
                ?, ?, 'Co', 'Role', 'platform_bookmark', 'wecanfindintern', ?,
                '2026-01-01T00:00:00.000000Z', '2026-01-01T00:00:00.000000Z'
            );""",
            [
                (str(uuid4()), str(job_id_1), "interested"),
                (str(uuid4()), str(job_id_2), "applied"),
            ],
        )
    )

    # 1. Interested stage -> safely deleted
    deleted, stage = asyncio.run(repo.unbookmark_job(job_id_1))
    assert deleted is True
    assert stage is None

    # 2. Applied stage -> protected
    deleted, stage = asyncio.run(repo.unbookmark_job(job_id_2))
    assert deleted is False
    assert stage == "applied"

    # 3. Not found -> not deleted
    deleted, stage = asyncio.run(repo.unbookmark_job(missing_id))
    assert deleted is False
    assert stage is None


def test_bookmark_waterlooworks_job_includes_salary(user_store: SqliteStore):
    repo = TrackerRepository(user_store)
    item = asyncio.run(
        repo.bookmark_waterlooworks_job(
            source_job_id="123456",
            company_name="Acme Corp",
            title="Software Developer",
            salary_text="$40/hr",
        )
    )
    assert item is not None
    assert item.external_job_id == "123456"
    assert item.salary_text == "$40/hr"
    assert item.source == TrackerSource.WATERLOO_WORK


def test_sync_waterlooworks_application_creates_applied_tracker_record(user_store: SqliteStore):
    now = datetime.now(UTC)
    repo = TrackerRepository(user_store)
    item = asyncio.run(
        repo.sync_waterlooworks_application(
            source_job_id="471365",
            company_name="Forward Inc",
            title="GTM Engineering",
            stage=ApplicationStage.APPLIED,
            waterlooworks_status="Applied",
            submitted_at=now,
            location_text="Austin, Texas, United States",
            work_mode="remote",
            job_description="Build GTM systems.",
            salary_text="CAD 40–60 /hourly",
        )
    )
    assert item.external_job_id == "471365"
    assert item.stage == ApplicationStage.APPLIED


def test_sync_waterlooworks_application_preserves_user_stage_and_archive_state(
    user_store: SqliteStore,
):
    now = datetime.now(UTC)
    repo = TrackerRepository(user_store)
    created = asyncio.run(
        repo.sync_waterlooworks_application(
            source_job_id="471365",
            company_name="Forward Inc",
            title="GTM Engineering",
            stage=ApplicationStage.APPLIED,
            waterlooworks_status="Applied",
            submitted_at=now,
        )
    )
    # User promotes to offer locally
    asyncio.run(
        repo.update_application(created.id, TrackerUpdateRequest(stage=ApplicationStage.OFFER))
    )
    # Subsequent WaterlooWorks sync reports rejected externally
    item = asyncio.run(
        repo.sync_waterlooworks_application(
            source_job_id="471365",
            company_name="Forward Inc",
            title="GTM Engineering",
            stage=ApplicationStage.REJECTED,
            waterlooworks_status="Not selected",
            submitted_at=now,
            job_url="https://example.test/jobs/471365",
        )
    )
    assert item.stage == ApplicationStage.OFFER
    assert item.external_stage == ApplicationStage.REJECTED
    assert item.external_status == "Not selected"
