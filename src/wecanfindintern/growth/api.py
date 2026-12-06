"""REST endpoints for gap reports, growth plans, daily tasks, and check-ins."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from wecanfindintern.growth.models import (
    GapReport,
    GrowthPlan,
    GrowthPlanDetail,
    PlanCheckin,
    PlanTask,
    TaskPatchRequest,
    TodayTasksResponse,
)
from wecanfindintern.growth.public import GrowthFacade

growth_router = APIRouter(prefix="/api/v1/growth", tags=["Growth"])


def _facade(request: Request) -> GrowthFacade:
    existing = getattr(request.app.state, "growth", None)
    if existing is not None:
        return existing
    knowledge = getattr(request.app.state, "knowledge", None)
    return GrowthFacade(request.app.state.database.user, knowledge=knowledge)


@growth_router.get("/gap-reports", response_model=list[GapReport])
async def list_gap_reports(request: Request) -> list[GapReport]:
    return await _facade(request).list_gap_reports()


@growth_router.get("/gap-reports/{report_id}", response_model=GapReport)
async def get_gap_report(report_id: str, request: Request) -> GapReport:
    report = await _facade(request).get_gap_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Gap report not found")
    return report


@growth_router.get("/plans", response_model=list[GrowthPlan])
async def list_growth_plans(request: Request, status: str | None = None) -> list[GrowthPlan]:
    return await _facade(request).list_plans(status=status)


@growth_router.get("/plans/{plan_id}", response_model=GrowthPlanDetail)
async def get_growth_plan(plan_id: str, request: Request) -> GrowthPlanDetail:
    plan = await _facade(request).get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Growth plan not found")
    return plan


@growth_router.get("/today", response_model=TodayTasksResponse)
async def get_today_tasks(request: Request) -> TodayTasksResponse:
    return await _facade(request).get_today_tasks()


@growth_router.patch("/tasks/{task_id}", response_model=PlanTask)
async def patch_plan_task(task_id: str, payload: TaskPatchRequest, request: Request) -> PlanTask:
    updated = await _facade(request).update_task(task_id, status=payload.status, note=payload.note)
    if updated is None:
        raise HTTPException(status_code=404, detail="Plan task not found")
    return updated


@growth_router.get("/checkins", response_model=list[PlanCheckin])
async def list_plan_checkins(
    request: Request, status: str | None = None, plan_id: str | None = None
) -> list[PlanCheckin]:
    return await _facade(request).list_checkins(status=status, plan_id=plan_id)
