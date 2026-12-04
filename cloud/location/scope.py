"""Postings that list several places, and whether a posting is one we collect.

A posting may name several offices ("London, UK; Toronto, ON"). It is kept
when any of them is in the US or Canada, or Remote, and that first in-scope
place becomes the job's one stored location.
"""

from __future__ import annotations

from collections.abc import Iterable

from .gazetteer import SCOPE_COUNTRIES
from .model import Location, is_remote_location
from .parser import parse_location
from .text import split_places


def parse_places(
    texts: Iterable[str | None], *, known_country: str | None = None
) -> list[Location]:
    """Parse every place named in ``texts``, splitting lists such as ``"A; B"``."""
    return [
        parse_location(place, known_country=known_country)
        for text in texts
        for place in split_places(text)
    ]


def in_scope(location: Location, countries: Iterable[str] = SCOPE_COUNTRIES) -> bool:
    """Remote, or in one of ``countries``."""
    return is_remote_location(location) or location.country_code in set(countries)


def primary_location(
    locations: Iterable[Location], countries: Iterable[str] = SCOPE_COUNTRIES
) -> Location | None:
    """The first in-scope place, or None when the posting is out of scope."""
    allowed = set(countries)
    return next((loc for loc in locations if in_scope(loc, allowed)), None)
