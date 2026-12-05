"""WaterlooWorks bookmark HTTP routes mounted under /api/v1/tracker."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from wecanfindintern.tracker.models import TrackedApplication, TrackedExternalJobState
from wecanfindintern.tracker.repository import TrackerRepository
from wecanfindintern.waterlooworks.integrations.tracker import waterlooworks_tracker_fields

waterlooworks_tracker_router = APIRouter(
    prefix="/api/v1/tracker", tags=["Application Tracker"]
)


def _tracker_repo(request: Request) -> TrackerRepository:
    return TrackerRepository(request.app.state.database.user)


TrackerRepoDep = Annotated[TrackerRepository, Depends(_tracker_repo)]


@waterlooworks_tracker_router.get(
    "/bookmarks/waterlooworks", response_model=list[TrackedExternalJobState]
)
async def get_waterlooworks_bookmarks(
    repo: TrackerRepoDep,
) -> list[TrackedExternalJobState]:
    rows = await repo.list_tracked_external_states()
    return [
        TrackedExternalJobState(**row)
        for row in rows
        if row.get("source") == "waterloo_work"
    ]


@waterlooworks_tracker_router.put(
    "/bookmarks/waterlooworks/{source_job_id}", response_model=TrackedApplication
)
async def bookmark_waterlooworks_job(
    source_job_id: str,
    request: Request,
    repo: TrackerRepoDep,
) -> TrackedApplication:
    job = await request.app.state.waterlooworks.get_job(source_job_id)
    if not job:
        raise HTTPException(status_code=404, detail="WaterlooWorks job not found")
    item = await repo.bookmark_waterlooworks_job(**waterlooworks_tracker_fields(job))
    if not item:
        raise HTTPException(status_code=500, detail="Could not bookmark WaterlooWorks job")
    return item


@waterlooworks_tracker_router.delete("/bookmarks/waterlooworks/{source_job_id}")
async def unbookmark_waterlooworks_job(
    source_job_id: str, repo: TrackerRepoDep
) -> dict[str, Any]:
    deleted, stage = await repo.unbookmark_waterlooworks_job(source_job_id)
    if deleted:
        return {"success": True, "deleted": True}
    if stage:
        return {
            "success": False,
            "deleted": False,
            "protected": True,
            "stage": stage,
            "message": (
                f"This application is currently in stage '{stage}' and is protected "
                "in your Tracker."
            ),
        }
    raise HTTPException(status_code=404, detail="Tracked job not found")
