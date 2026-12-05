"""HTTP routes for platform and WaterlooWorks job bookmarks."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from wecanfindintern.tracker.features.dependencies import TrackerRepoDep
from wecanfindintern.tracker.models import (
    TrackedApplication,
    TrackedExternalJobState,
    TrackedJobState,
)
from wecanfindintern.waterlooworks.integrations.tracker import waterlooworks_tracker_fields

router = APIRouter()


@router.get("/bookmarks", response_model=list[TrackedJobState])
async def get_tracked_job_states(repo: TrackerRepoDep) -> list[TrackedJobState]:
    return await repo.list_tracked_job_states()


@router.get("/bookmarks/waterlooworks", response_model=list[TrackedExternalJobState])
async def get_waterlooworks_bookmarks(repo: TrackerRepoDep) -> list[TrackedExternalJobState]:
    rows = await repo.list_tracked_external_states()
    return [
        TrackedExternalJobState(**row)
        for row in rows
        if row.get("source") == "waterloo_work"
    ]


@router.put("/bookmarks/waterlooworks/{source_job_id}", response_model=TrackedApplication)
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


@router.delete("/bookmarks/waterlooworks/{source_job_id}")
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


@router.put("/bookmarks/{job_id}", response_model=TrackedApplication)
async def bookmark_platform_job(job_id: UUID, repo: TrackerRepoDep) -> TrackedApplication:
    item = await repo.bookmark_job(job_id)
    if not item:
        raise HTTPException(status_code=404, detail="Job not found")
    return item


@router.delete("/bookmarks/{job_id}")
async def unbookmark_platform_job(job_id: UUID, repo: TrackerRepoDep) -> dict[str, Any]:
    deleted, stage = await repo.unbookmark_job(job_id)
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
