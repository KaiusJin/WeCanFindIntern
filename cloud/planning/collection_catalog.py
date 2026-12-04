"""Expand a scoped keyword catalog into executable collection plans."""

from __future__ import annotations

import re
from typing import Any

from cloud.location import COUNTRY_NAMES

# The country each search runs in, as Indeed's country selector spells it.
COUNTRY_INDEED_NAMES = {"CA": "Canada", "US": "USA"}


def expand_collection_catalog(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict) or "keyword_groups" not in raw:
        raise ValueError("collection config must be a plan list or keyword catalog")

    defaults = raw.get("defaults", {})
    sites = raw.get("sites", ["indeed", "linkedin"])
    locations = raw.get("locations", [])
    source_overrides = raw.get("source_overrides", {})
    unsupported = sorted(set(sites) - {"indeed", "linkedin"})
    if unsupported:
        raise ValueError(f"Unsupported collection sources: {', '.join(unsupported)}")
    plans: list[dict[str, Any]] = []
    for group in raw["keyword_groups"]:
        domain = group["domain"]
        for keyword in group["keywords"]:
            for location in locations:
                country_code = location["country_code"].upper()
                if country_code not in COUNTRY_INDEED_NAMES:
                    raise ValueError(f"unsupported catalog country: {country_code}")
                plans.append(
                    {
                        "name": f"{country_code.lower()}-{_slug(domain)}-{_slug(keyword)}",
                        "enabled": True,
                        "country_code": country_code,
                        "sites": sites,
                        "query": {
                            "search_term": keyword,
                            # Both boards search a whole country by its name.
                            "location": COUNTRY_NAMES[country_code],
                            "country_indeed": COUNTRY_INDEED_NAMES[country_code],
                            "distance": defaults.get("distance", 100),
                            "description_format": "markdown",
                            "linkedin_fetch_description": defaults.get(
                                "linkedin_fetch_description", True
                            ),
                            # WeCanFindIntern preserves the provider interval and performs
                            # its own validated annualization after deduplication.
                            "enforce_annual_salary": False,
                            "verbose": defaults.get("verbose", 1),
                            "source_overrides": source_overrides,
                        },
                        "interval_seconds": defaults.get("interval_seconds", 43_200),
                        "page_size": defaults.get("page_size", 25),
                        "max_results_per_source": defaults.get("max_results_per_source", 40),
                        # Per-source overrides: Indeed has no practical rate limit and
                        # pages with a cursor, so it is read to the end in one call.
                        "page_size_by_source": dict(defaults.get("page_size_by_source", {})),
                        "max_results_by_source": dict(defaults.get("max_results_by_source", {})),
                        "max_attempts": defaults.get("max_attempts", 3),
                    }
                )
    return plans


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
