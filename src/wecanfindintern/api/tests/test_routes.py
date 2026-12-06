"""Route-level contract tests that run without a database."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import FastAPI

from wecanfindintern.agent.api import (
    configure_agent_embedding,
    delete_agent_session,
)
from wecanfindintern.agent.models import AgentEmbeddingConfigRequest
from wecanfindintern.api.app import app
from wecanfindintern.catalog.api import _repository, jobs_router
from wecanfindintern.catalog.models import JobPage
from wecanfindintern.tracker.api import build_tracker_csv, export_tracker_csv


def test_agent_embedding_config_updates_and_wakes_resident_indexer():
    class FakeIndexer:
        def __init__(self):
            self.config = None
            self.wakes = 0

        def update_embedding_config(self, config):
            if self.config == config:
                return False
            self.config = config
            self.wakes += 1
            return True

    indexer = FakeIndexer()
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(recommendation_indexer=indexer))
    )
    payload = AgentEmbeddingConfigRequest(
        provider="Ollama",
        model="qwen3-embedding:0.6b",
        dimensions=768,
        api_base="http://localhost:11434/v1",
    )

    result = asyncio.run(configure_agent_embedding(payload, request))

    assert result == {
        "configured": True,
        "changed": True,
        "provider": "Ollama",
        "model": "qwen3-embedding:0.6b",
        "dimensions": 768,
    }
    assert indexer.config.api_base == "http://localhost:11434"
    assert indexer.wakes == 1

    repeated = asyncio.run(configure_agent_embedding(payload, request))
    assert repeated["changed"] is False
    assert indexer.wakes == 1


def test_agent_session_delete_route():
    class FakeAgentRepo:
        def __init__(self, deleted):
            self.deleted = deleted

        async def list_session_workflow_ids(self, _session_id):
            return ["thread-1"]

        async def delete_session(self, _session_id):
            return self.deleted

    class FakeCheckpoints:
        deleted: list[str] = []

        async def delete_threads(self, ids):
            self.deleted.extend(ids)

    checkpoints = FakeCheckpoints()
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(agent_workflows=SimpleNamespace(checkpoints=checkpoints))
        )
    )
    assert asyncio.run(
        delete_agent_session(uuid4(), repo=FakeAgentRepo(True), request=request)
    ) == {"deleted": True}
    assert checkpoints.deleted == ["thread-1"]

    from fastapi import HTTPException

    try:
        asyncio.run(delete_agent_session(uuid4(), repo=FakeAgentRepo(False), request=request))
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("expected HTTPException for missing agent session")


def test_tracker_csv_export_route():
    class FakeTrackerRepo:
        async def list_all_for_export(self, *, query=None, stage=None):
            return []

    response = asyncio.run(export_tracker_csv(repo=FakeTrackerRepo()))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    body = build_tracker_csv([])
    assert body.startswith(
        "Company,Role,Stage,Location,Work mode,Source,Applied at,"
        "Application deadline,External status,Salary,Job URL"
    )


def test_openapi_contract_covers_frontend_endpoints():
    spec = app.openapi()
    paths = spec["paths"]

    assert "post" in paths["/api/v1/profile/resumes"]
    assert "/api/v1/tracker/export.csv" in paths
    assert "patch" in paths["/api/v1/tracker/bulk"]
    assert "get" in paths["/api/v1/tracker/bookmarks/waterlooworks"]
    assert "put" in paths["/api/v1/tracker/bookmarks/waterlooworks/{source_job_id}"]
    assert "delete" in paths["/api/v1/tracker/bookmarks/waterlooworks/{source_job_id}"]
    assert "post" in paths["/api/v1/waterlooworks/applications/sync"]
    assert "post" in paths["/api/v1/agent/sessions"]
    assert "put" in paths["/api/v1/agent/embedding-config"]
    assert "delete" in paths["/api/v1/agent/sessions/{session_id}"]
    assert "post" in paths["/api/v1/agent/sessions/{session_id}/messages"]
    assert "get" in paths["/api/v1/agent/turns/{turn_id}/events"]
    assert "post" in paths["/api/v1/agent/workflows/{workflow_id}/resume"]
    assert "post" in paths["/api/v1/agent/workflows/{workflow_id}/cancel"]
    assert "post" in paths["/api/v1/agent/workflows/start/{name}"]
    assert "get" in paths["/api/v1/agent/sessions/{session_id}/workflows"]
    assert "post" in paths["/api/v1/cover-letter/generate/stream"]

    analyze = paths["/api/v1/interview/analyze"]["post"]["requestBody"]["content"][
        "multipart/form-data"
    ]["schema"]
    schema_ref = analyze["$ref"].split("/")[-1]
    properties = spec["components"]["schemas"][schema_ref]["properties"]
    assert "audio_file" in properties
    assert "post" in paths["/api/v1/interview/sessions/stream"]
    assert "get" in paths["/api/v1/interview/sessions"]
    assert "get" in paths["/api/v1/interview/sessions/{session_id}"]
    assert "delete" in paths["/api/v1/interview/sessions/{session_id}"]
    assert "get" in paths["/api/v1/interview/trend"]


def test_jobs_route_accepts_repeated_multi_value_filters():
    class FakeJobsRepo:
        filters = None

        async def list_jobs(self, filters, *, semantic_ranks=None):
            del semantic_ranks
            self.filters = filters
            return JobPage(items=[], next_cursor=None, has_more=False)

    repo = FakeJobsRepo()
    test_app = FastAPI()
    test_app.include_router(jobs_router)
    test_app.dependency_overrides[_repository] = lambda: repo

    async def request_jobs():
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(
                "/api/v1/jobs",
                params=[
                    ("country", "CA"),
                    ("country", "US"),
                    ("region", "ON,CA"),
                    ("region", "NY,US"),
                    ("work_mode", "hybrid"),
                    ("work_mode", "remote"),
                ],
            )

    response = asyncio.run(request_jobs())

    assert response.status_code == 200
    assert repo.filters.countries == ["CA", "US"]
    assert repo.filters.regions == ["ON,CA", "NY,US"]
    assert repo.filters.work_modes == ["hybrid", "remote"]
