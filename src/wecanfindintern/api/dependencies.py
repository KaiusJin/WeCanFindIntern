"""Shared FastAPI dependency providers (Composition Root wiring)."""

from fastapi import Request

from wecanfindintern.catalog.facade import CatalogFacade
from wecanfindintern.catalog.features.browse_jobs.queries import JobReadRepository
from wecanfindintern.profile.repository import ProfileRepository
from wecanfindintern.tracker.repository import TrackerRepository


def get_job_repository(request: Request) -> JobReadRepository:
    return JobReadRepository(request.app.state.database.catalog)


def get_profile_repository(request: Request) -> ProfileRepository:
    return ProfileRepository(request.app.state.database.user)


def get_tracker_repository(request: Request) -> TrackerRepository:
    db = request.app.state.database
    return TrackerRepository(db.user, public_job_lookup=CatalogFacade(db.catalog))
