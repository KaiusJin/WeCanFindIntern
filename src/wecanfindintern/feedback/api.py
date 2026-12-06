"""REST endpoints for feedback telemetry, explicit preferences, and overrides."""

from __future__ import annotations

from fastapi import APIRouter, Request

from wecanfindintern.feedback.models import (
    CareerPreferencesResponse,
    CareerPreferencesUpdateRequest,
    FeedbackInsightsResponse,
    FeedbackOverride,
    FeedbackOverrideDeleteRequest,
    FeedbackOverrideRequest,
    InteractionEventBatchRequest,
)
from wecanfindintern.feedback.public import FeedbackFacade

feedback_router = APIRouter(prefix="/api/v1/feedback", tags=["Feedback"])


def _facade(request: Request) -> FeedbackFacade:
    existing = getattr(request.app.state, "feedback", None)
    if existing is not None:
        return existing
    return FeedbackFacade(request.app.state.database.user)


@feedback_router.post("/events")
async def record_feedback_events(
    payload: InteractionEventBatchRequest, request: Request
) -> dict[str, int]:
    ids = await _facade(request).record_batch(payload.events)
    return {"recorded": len(ids)}


@feedback_router.get("/preferences", response_model=CareerPreferencesResponse)
async def get_career_preferences(request: Request) -> CareerPreferencesResponse:
    return CareerPreferencesResponse(items=await _facade(request).get_preferences())


@feedback_router.put("/preferences", response_model=CareerPreferencesResponse)
async def update_career_preferences(
    payload: CareerPreferencesUpdateRequest, request: Request
) -> CareerPreferencesResponse:
    items = await _facade(request).set_preferences(payload.items)
    return CareerPreferencesResponse(items=items)


@feedback_router.get("/insights", response_model=FeedbackInsightsResponse)
async def get_feedback_insights(request: Request) -> FeedbackInsightsResponse:
    return await _facade(request).get_insights()


@feedback_router.put("/overrides", response_model=list[FeedbackOverride])
async def upsert_feedback_override(
    payload: FeedbackOverrideRequest, request: Request
) -> list[FeedbackOverride]:
    return await _facade(request).set_override(payload.feature, payload.value, payload.action)


@feedback_router.delete("/overrides")
async def delete_feedback_override(
    payload: FeedbackOverrideDeleteRequest, request: Request
) -> dict[str, bool]:
    deleted = await _facade(request).remove_override(payload.feature, payload.value)
    return {"deleted": deleted}
