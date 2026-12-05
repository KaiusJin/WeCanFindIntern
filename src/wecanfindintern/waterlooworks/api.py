"""HTTP entry points for WaterlooWorks connection, sync, collection, and job browsing."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from wecanfindintern.tracker.repository import TrackerRepository
from wecanfindintern.waterlooworks.features.browse_jobs.api import router as jobs_router
from wecanfindintern.waterlooworks.features.dependencies import ServiceDep
from wecanfindintern.waterlooworks.integrations.tracker import sync_waterlooworks_job_to_tracker

waterlooworks_router = APIRouter(prefix="/api/v1/waterlooworks", tags=["WaterlooWorks"])


def _tracker_repository(request: Request) -> TrackerRepository:
    return TrackerRepository(request.app.state.database.user)


@waterlooworks_router.get("/status")
async def status(service: ServiceDep) -> dict[str, Any]:
    return await service.get_status()


@waterlooworks_router.post("/launch")
async def launch(service: ServiceDep) -> dict[str, Any]:
    try:
        return await service.launch()
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@waterlooworks_router.post("/collect", status_code=202)
async def collect(service: ServiceDep) -> dict[str, Any]:
    try:
        return await service.start_collection()
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@waterlooworks_router.post("/applications/sync", status_code=202)
async def sync_applications(
    service: ServiceDep,
    tracker: Annotated[TrackerRepository, Depends(_tracker_repository)],
) -> dict[str, Any]:
    try:

        async def sync_one(job: dict[str, Any]) -> object:
            return await sync_waterlooworks_job_to_tracker(tracker, job)

        return await service.start_application_sync(sync_one)
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


waterlooworks_router.include_router(jobs_router)
