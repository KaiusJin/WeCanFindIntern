"""Shared FastAPI dependency provider for Tracker vertical slices."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from wecanfindintern.tracker.repository import TrackerRepository


def get_tracker_repository(request: Request) -> TrackerRepository:
    db = request.app.state.database
    lookup = getattr(request.app.state, "public_job_lookup", None)
    return TrackerRepository(db.user, public_job_lookup=lookup, catalog_store=db.catalog)


TrackerRepoDep = Annotated[TrackerRepository, Depends(get_tracker_repository)]
