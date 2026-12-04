"""Collector locations: recognize, normalize, scope and display places.

Used only by the cloud collection pipeline. It produces the domain
``Location`` model, so stored jobs keep one shape.

Layout of this package:

- ``model``      the domain ``Location`` stored on jobs, plus Remote helpers
- ``gazetteer``  countries, states/provinces and cities (pycountry, GeoNames)
- ``text``       cleaning raw text: remote markers, work-mode labels, lists
- ``parser``     one place -> ``Location``, from structured fields or text
- ``scope``      postings with several places; US/Canada/Remote scope
- ``display``    the user-facing spelling

Callers import from this package, not from the modules.
"""

from .display import format_location_display
from .gazetteer import COUNTRY_NAMES, REGION_NAMES, SCOPE_COUNTRIES, country_from_field
from .model import Location, is_remote_location, remote_location
from .parser import parse_location, resolve_location
from .scope import in_scope, parse_places, primary_location
from .text import is_remote

__all__ = [
    "COUNTRY_NAMES",
    "REGION_NAMES",
    "SCOPE_COUNTRIES",
    "Location",
    "country_from_field",
    "format_location_display",
    "in_scope",
    "is_remote",
    "is_remote_location",
    "parse_location",
    "parse_places",
    "primary_location",
    "remote_location",
    "resolve_location",
]
