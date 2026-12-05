"""Shared FastAPI dependency provider for Tracker vertical slices."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from wecanfindintern.catalog.facade import CatalogFacade
from wecanfindintern.tracker.repository import TrackerRepository


def get_tracker_repository(request: Request) -> TrackerRepository:
    db = request.app.state.database
    return TrackerRepository(db.user, public_job_lookup=CatalogFacade(db.catalog))


TrackerRepoDep = Annotated[TrackerRepository, Depends(get_tracker_repository)]
