"""FastAPI router composition for the Application Tracker bounded context."""

from __future__ import annotations

from fastapi import APIRouter

from wecanfindintern.tracker.features.bookmarks.api import router as bookmarks_router
from wecanfindintern.tracker.features.export_csv.api import (
    build_tracker_csv,
    export_tracker_csv,
)
from wecanfindintern.tracker.features.export_csv.api import (
    router as export_csv_router,
)
from wecanfindintern.tracker.features.manage_applications.api import (
    router as manage_applications_router,
)

tracker_router = APIRouter(tags=["Application Tracker"])
# Register static-prefix slices before /{application_id} catch-all paths.
tracker_router.include_router(bookmarks_router, prefix="/api/v1/tracker")
tracker_router.include_router(export_csv_router, prefix="/api/v1/tracker")
tracker_router.include_router(manage_applications_router, prefix="/api/v1/tracker")

__all__ = ["build_tracker_csv", "export_tracker_csv", "tracker_router"]
