"""The ``Location`` value object the collector produces.

``Location`` itself is the domain model stored on ``NormalizedJob``; the
collector only adds how Remote is written. A remote location carries no city,
region or country: Remote is Remote.
"""

from __future__ import annotations

from wecanfindintern.domain.location import Location

REMOTE = "remote"

__all__ = ["REMOTE", "Location", "is_remote_location", "remote_location"]


def remote_location() -> Location:
    return Location(normalized=REMOTE)


def is_remote_location(location: Location) -> bool:
    return location.normalized == REMOTE
