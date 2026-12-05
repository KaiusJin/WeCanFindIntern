"""Shared FastAPI dependency provider for Tracker vertical slices."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from wecanfindintern.api.dependencies import get_tracker_repository
from wecanfindintern.tracker.repository import TrackerRepository

TrackerRepoDep = Annotated[TrackerRepository, Depends(get_tracker_repository)]
