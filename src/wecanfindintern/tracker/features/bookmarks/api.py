"""HTTP routes for public catalog job bookmarks."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from wecanfindintern.tracker.features.dependencies import TrackerRepoDep
from wecanfindintern.tracker.models import TrackedApplication, TrackedJobState

router = APIRouter()


@router.get("/bookmarks", response_model=list[TrackedJobState])
async def get_tracked_job_states(repo: TrackerRepoDep) -> list[TrackedJobState]:
    return await repo.list_tracked_job_states()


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
