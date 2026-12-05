"""Shared in-process facets cache state for the Catalog bounded context."""

from __future__ import annotations

import time

from wecanfindintern.application.job_models import JobFacetsResponse

FACETS_CACHE_TTL_SECONDS = 120
_facets_cache_at = 0.0
_facets_cache_payload: JobFacetsResponse | None = None


def get_cached_facets() -> JobFacetsResponse | None:
    if _facets_cache_payload is not None and (
        time.monotonic() - _facets_cache_at < FACETS_CACHE_TTL_SECONDS
    ):
        return _facets_cache_payload
    return None


def set_cached_facets(payload: JobFacetsResponse) -> None:
    global _facets_cache_at, _facets_cache_payload
    _facets_cache_at = time.monotonic()
    _facets_cache_payload = payload


def invalidate_facets_cache() -> None:
    global _facets_cache_at, _facets_cache_payload
    _facets_cache_at = 0.0
    _facets_cache_payload = None
