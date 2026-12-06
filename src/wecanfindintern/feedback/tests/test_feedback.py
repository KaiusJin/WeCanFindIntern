"""Unit and integration tests for the feedback bounded context (P2)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from wecanfindintern.db.pool import DEFAULT_SCHEMA_DIR, Database
from wecanfindintern.feedback.api import feedback_router
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.models import CareerPreferenceItem, InteractionEventIn
from wecanfindintern.feedback.public import FeedbackFacade
from wecanfindintern.platform.config import Settings
from wecanfindintern.platform.events import event_bus
from wecanfindintern.tracker.models import (
    ApplicationStage,
    TrackerCreateRequest,
    TrackerUpdateRequest,
)
from wecanfindintern.tracker.repository import TrackerRepository


def _make_db(tmp_path: Path) -> Database:
    return Database(
        Settings(
            user_db_path=tmp_path / "user.sqlite3",
            catalog_db_path=tmp_path / "catalog.sqlite3",
            schema_dir=DEFAULT_SCHEMA_DIR,
        )
    )


def test_extract_job_features_normalizes_role_seniority_skills_and_term() -> None:
    snap = extract_job_features(
        {
            "title": "Backend Software Engineer Intern",
            "company_name": "Shopify",
            "location_text": "Toronto, ON",
            "region_code": "ON",
            "work_mode": "Hybrid",
            "opportunity_type": "internship",
            "skill_tags": ["Python3", "Postgres", "k8s", "python"],
            "recruiting_year": 2027,
            "recruiting_season": "Summer",
        }
    )
    assert snap.company == "shopify"
    assert snap.role_family == "backend"
    assert snap.seniority == "intern"
    assert snap.location == "toronto, on"
    assert snap.region == "on"
    assert snap.work_mode == "hybrid"
    assert snap.opportunity_type == "internship"
    assert snap.skills == ["python", "postgresql", "kubernetes"]
    assert snap.term == "2027 summer"


def test_record_batch_enriches_features_and_drops_short_dwell(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        try:
            loaded_calls: list[tuple[str, str]] = []

            async def fake_loader(source: str, job_id: str) -> dict[str, Any] | None:
                loaded_calls.append((source, job_id))
                return {
                    "title": "Machine Learning Co-op",
                    "company_name": "Cohere",
                    "region_code": "ON",
                    "skill_tags": ["PyTorch", "Python"],
                }

            facade = FeedbackFacade(db.user, job_loader=fake_loader)
            ids = await facade.record_batch(
                [
                    InteractionEventIn(
                        event_type="open",
                        job_source="public",
                        job_id="job-1",
                        surface="jobs_board",
                    ),
                    InteractionEventIn(
                        event_type="dwell",
                        job_source="public",
                        job_id="job-1",
                        surface="jobs_board",
                        dwell_ms=1500,  # below 3s -> dropped
                    ),
                    InteractionEventIn(
                        event_type="dwell",
                        job_source="public",
                        job_id="job-1",
                        surface="jobs_board",
                        dwell_ms=12000,
                    ),
                ]
            )
            assert len(ids) == 2
            # Loader cached per (source, job_id) within the batch
            assert loaded_calls == [("public", "job-1")]

            events = await facade.list_events()
            assert len(events) == 2
            assert events[0].features["role_family"] == "ml"
            assert events[0].features["company"] == "cohere"
            assert events[0].features["skills"] == ["pytorch", "python"]
        finally:
            await db.close()

    asyncio.run(scenario())


def test_tracker_mutations_emit_feedback_events_with_snapshots(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        event_bus.clear()
        try:
            facade = FeedbackFacade(db.user)
            event_bus.subscribe("tracker.application_created", facade.handle_tracker_event)
            event_bus.subscribe("tracker.application_deleted", facade.handle_tracker_event)
            event_bus.subscribe("tracker.stage_changed", facade.handle_tracker_event)

            tracker = TrackerRepository(db.user)
            app = await tracker.create_application(
                TrackerCreateRequest(
                    title="Frontend Developer Intern",
                    company_name="Vercel",
                    source_type="manual",
                    work_mode="remote",
                )
            )
            await tracker.update_application(
                app.id, TrackerUpdateRequest(stage=ApplicationStage.APPLIED)
            )
            await tracker.update_application(
                app.id, TrackerUpdateRequest(stage=ApplicationStage.INTERVIEW)
            )
            await tracker.delete_application(app.id)

            # Yield to let publish_nowait tasks complete
            await asyncio.sleep(0.05)

            events = await facade.list_events()
            types = {e.event_type for e in events}
            assert types == {"save", "apply", "interview", "unsave"}
            for e in events:
                assert e.surface == "tracker"
                assert e.origin == "user"
                assert e.features["company"] == "vercel"
                assert e.features["role_family"] == "frontend"
                assert e.features["work_mode"] == "remote"
        finally:
            event_bus.clear()
            await db.close()

    asyncio.run(scenario())


def test_feedback_api_events_preferences_overrides_and_insights(tmp_path: Path) -> None:
    db = _make_db(tmp_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.open()
        app.state.database = db
        app.state.feedback = FeedbackFacade(db.user)
        try:
            yield
        finally:
            await db.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(feedback_router)

    with TestClient(app) as client:
        # 1. Batch events
        res = client.post(
            "/api/v1/feedback/events",
            json={
                "events": [
                    {
                        "event_type": "dismiss",
                        "job_source": "public",
                        "job_id": "j-42",
                        "surface": "jobs_board",
                        "reason": "location",
                    }
                ]
            },
        )
        assert res.status_code == 200
        assert res.json() == {"recorded": 1}

        # 2. Explicit preferences round-trip
        put_pref = client.put(
            "/api/v1/feedback/preferences",
            json={
                "items": [
                    {"key": "target_roles", "value": ["backend", "ml"], "hard": False},
                    {"key": "locations", "value": ["Toronto, ON"], "hard": True},
                ]
            },
        )
        assert put_pref.status_code == 200
        assert len(put_pref.json()["items"]) == 2

        get_pref = client.get("/api/v1/feedback/preferences")
        assert get_pref.status_code == 200
        by_key = {item["key"]: item for item in get_pref.json()["items"]}
        assert by_key["locations"]["hard"] is True
        assert by_key["target_roles"]["value"] == ["backend", "ml"]

        # 3. Overrides upsert + insights + delete
        put_ov = client.put(
            "/api/v1/feedback/overrides",
            json={"feature": "company", "value": "Acme Corp", "action": "ban"},
        )
        assert put_ov.status_code == 200
        assert put_ov.json()[0]["value"] == "acme corp"

        insights = client.get("/api/v1/feedback/insights")
        assert insights.status_code == 200
        body = insights.json()
        assert body["event_count"] == 1
        assert len(body["overrides"]) == 1

        del_ov = client.request(
            "DELETE",
            "/api/v1/feedback/overrides",
            json={"feature": "company", "value": "Acme Corp"},
        )
        assert del_ov.status_code == 200
        assert del_ov.json() == {"deleted": True}


def test_legacy_preferences_dict_bridge(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = _make_db(tmp_path)
        await db.open()
        try:
            facade = FeedbackFacade(db.user)
            await facade.set_preferences(
                [
                    CareerPreferenceItem(key="target_roles", value=["backend", "infra"]),
                    CareerPreferenceItem(key="locations", value=["Toronto", "Waterloo"]),
                    CareerPreferenceItem(key="work_modes", value=["remote", "hybrid"]),
                ]
            )
            legacy = await facade.legacy_preferences_dict()
            assert legacy == {
                "TARGET_ROLES": "backend, infra",
                "TARGET_LOCATIONS": "Toronto, Waterloo",
                "WORK_MODE": "remote, hybrid",
            }
        finally:
            await db.close()

    asyncio.run(scenario())
