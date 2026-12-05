"""HTTP routes for tracker CRUD, bulk mutations, contract, and timeline events."""

from __future__ import annotations

import math
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Query

from wecanfindintern.tracker.features.dependencies import TrackerRepoDep
from wecanfindintern.tracker.models import (
    APPLICATION_STAGE_LABELS,
    TRACKER_SOURCE_LABELS,
    ApplicationStage,
    TrackedApplication,
    TrackerBulkDeleteRequest,
    TrackerBulkResult,
    TrackerBulkUpdateRequest,
    TrackerContractResponse,
    TrackerCreateRequest,
    TrackerEvent,
    TrackerListResponse,
    TrackerUpdateRequest,
)

router = APIRouter()


@router.get("/contract", response_model=TrackerContractResponse)
async def get_tracker_contract() -> TrackerContractResponse:
    """Expose the backend-owned stage/source vocabulary to the frontend."""

    return TrackerContractResponse(
        stages={stage.value: label for stage, label in APPLICATION_STAGE_LABELS.items()},
        sources={source.value: label for source, label in TRACKER_SOURCE_LABELS.items()},
    )


@router.get("", response_model=TrackerListResponse)
async def list_tracked_applications(
    repo: TrackerRepoDep,
    query: str | None = Query(default=None, max_length=200),
    stage: ApplicationStage | None = None,
    sort: Literal["updated", "created", "applied", "company"] = "updated",
    direction: Literal["asc", "desc"] = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=10, le=100),
) -> TrackerListResponse:
    items, total = await repo.list_applications(
        query=query,
        stage=stage,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )
    return TrackerListResponse(
        items=items,
        stats=await repo.get_stats(),
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total else 0,
    )


@router.patch("/bulk", response_model=TrackerBulkResult)
async def bulk_update_applications(
    payload: TrackerBulkUpdateRequest, repo: TrackerRepoDep
) -> TrackerBulkResult:
    if payload.stage is None:
        raise HTTPException(status_code=422, detail="No bulk update was specified")
    updated = await repo.bulk_update(payload.ids, stage=payload.stage)
    return TrackerBulkResult(updated=updated)


@router.delete("/bulk", response_model=TrackerBulkResult)
async def bulk_delete_applications(
    repo: TrackerRepoDep, payload: Annotated[TrackerBulkDeleteRequest, Body()]
) -> TrackerBulkResult:
    deleted = await repo.bulk_delete(payload.ids)
    return TrackerBulkResult(deleted=deleted)


@router.post("", response_model=TrackedApplication, status_code=201)
async def create_tracked_application(
    payload: TrackerCreateRequest, repo: TrackerRepoDep
) -> TrackedApplication:
    return await repo.create_application(payload)


@router.get("/{application_id}", response_model=TrackedApplication)
async def get_tracked_application(
    application_id: UUID, repo: TrackerRepoDep
) -> TrackedApplication:
    item = await repo.get_application(application_id)
    if not item:
        raise HTTPException(status_code=404, detail="Tracked application not found")
    return item


@router.patch("/{application_id}", response_model=TrackedApplication)
async def update_tracked_application(
    application_id: UUID, payload: TrackerUpdateRequest, repo: TrackerRepoDep
) -> TrackedApplication:
    try:
        updated = await repo.update_application(application_id, payload)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not updated:
        raise HTTPException(status_code=404, detail="Tracked application not found")
    return updated


@router.delete("/{application_id}")
async def delete_tracked_application(
    application_id: UUID, repo: TrackerRepoDep
) -> dict[str, bool]:
    if not await repo.delete_application(application_id):
        raise HTTPException(status_code=404, detail="Tracked application not found")
    return {"ok": True}


@router.get("/{application_id}/events", response_model=list[TrackerEvent])
async def list_tracker_events(
    application_id: UUID, repo: TrackerRepoDep
) -> list[TrackerEvent]:
    if not await repo.get_application(application_id):
        raise HTTPException(status_code=404, detail="Tracked application not found")
    return await repo.list_events(application_id)
