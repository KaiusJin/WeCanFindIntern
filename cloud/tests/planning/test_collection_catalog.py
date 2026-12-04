"""Unit tests for collection plan catalog expansion."""

from __future__ import annotations

import json

import pytest

from cloud.config import DEFAULT_PLAN_PATH
from cloud.planning.collection_catalog import expand_collection_catalog


def test_default_campaign_only_enables_indeed_and_linkedin() -> None:
    config = json.loads(DEFAULT_PLAN_PATH.read_text(encoding="utf-8"))

    assert config["sites"] == ["indeed", "linkedin"]
    assert "source_overrides" not in config


def test_expands_sites_from_config() -> None:
    raw = {
        "sites": ["indeed", "linkedin"],
        "locations": [{"country_code": "CA"}],
        "keyword_groups": [{"domain": "x", "keywords": ["intern"]}],
        "source_overrides": {"linkedin": {"easy_apply": True}},
    }
    plans = expand_collection_catalog(raw)
    assert len(plans) == 1
    assert plans[0]["sites"] == ["indeed", "linkedin"]
    overrides = plans[0]["query"]["source_overrides"]
    assert overrides["linkedin"]["easy_apply"] is True


@pytest.mark.parametrize(
    "site", ["google", "glassdoor", "zip_recruiter", "bayt", "naukri", "bdjobs"]
)
def test_removed_collection_sources_are_rejected(site: str) -> None:
    raw = {
        "sites": ["indeed", site],
        "locations": [{"country_code": "US"}],
        "keyword_groups": [{"domain": "x", "keywords": ["intern"]}],
    }
    with pytest.raises(ValueError, match="Unsupported collection sources"):
        expand_collection_catalog(raw)


def test_default_sites_and_unsupported_country() -> None:
    plans = expand_collection_catalog(
        {
            "locations": [{"country_code": "CA"}],
            "keyword_groups": [{"domain": "x", "keywords": ["intern"]}],
        }
    )
    assert plans[0]["sites"] == ["indeed", "linkedin"]
    with pytest.raises(ValueError, match="unsupported catalog country"):
        expand_collection_catalog(
            {
                "locations": [{"country_code": "IN"}],
                "keyword_groups": [{"domain": "x", "keywords": ["intern"]}],
            }
        )


def test_plans_search_the_whole_country_by_name() -> None:
    plans = expand_collection_catalog(
        {
            "locations": [{"country_code": "us"}, {"country_code": "CA"}],
            "keyword_groups": [{"domain": "x", "keywords": ["intern"]}],
        }
    )
    assert [(p["query"]["location"], p["query"]["country_indeed"]) for p in plans] == [
        ("United States", "USA"),
        ("Canada", "Canada"),
    ]
