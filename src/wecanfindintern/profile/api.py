"""FastAPI router exported by the Profile bounded context."""

from wecanfindintern.profile.features.edit_profile.api import (
    delete_resume,
    list_resumes,
    profile_router,
)

__all__ = ["delete_resume", "list_resumes", "profile_router"]
