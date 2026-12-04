"""One user-facing spelling for a place."""

from __future__ import annotations

from .gazetteer import COUNTRY_NAMES, REGION_NAMES
from .model import Location, is_remote_location
from .parser import parse_location


def format_location_display(location: Location, fallback: str | None = None) -> str | None:
    """``Toronto, Ontario, Canada``, ``Remote``, or ``fallback`` when unrecognized."""
    if is_remote_location(location):
        return "Remote"
    if location.country_code or location.region_code:
        region_name = (
            REGION_NAMES.get((location.country_code, location.region_code))
            if location.country_code and location.region_code
            else None
        )
        country_name = COUNTRY_NAMES.get(location.country_code) if location.country_code else None
        parts = (
            location.city,
            region_name or location.region_code,
            country_name or location.country_code,
        )
        return ", ".join(part for part in parts if part) or fallback
    return fallback or location.city


def clean_location_display(value: str | None, *, known_country: str | None = None) -> str | None:
    """Display spelling for a raw location string."""
    if not value or not value.strip():
        return None
    raw = value.strip()
    return format_location_display(parse_location(raw, known_country=known_country), fallback=raw)
