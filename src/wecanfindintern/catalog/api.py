"""FastAPI router export for the Public Job Catalog bounded context."""

from wecanfindintern.catalog.features.browse_jobs.api import _repository, jobs_router

__all__ = ["_repository", "jobs_router"]
