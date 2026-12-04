from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from cloud.sources.jobspy.adapter import (
    JOBSPY_COLUMNS,
    JobSpyQuery,
    build_source_fingerprint,
    canonicalize_url,
    clean_scalar,
    dataframe_to_records,
    merge_linkedin_details,
    normalize_record,
    stabilize_jobspy_frame,
)
from cloud.sources.jobspy.shared import dispatch
from cloud.sources.jobspy.shared.model import JobPost, JobResponse, JobType


def sample_row() -> dict:
    row = {column: None for column in JOBSPY_COLUMNS}
    row.update(
        {
            "id": "abc123",
            "site": "indeed",
            "job_url": "https://example.com/job/abc123?utm_source=test",
            "title": "Software Engineer Intern",
            "company": "Example Co",
            "location": "Toronto, ON, Canada",
            "date_posted": date(2026, 8, 24),
            "job_type": "internship, fulltime",
            "salary_source": "direct_data",
            "interval": "hourly",
            "min_amount": 25.0,
            "max_amount": 32.0,
            "currency": "CAD",
            "emails": "jobs@example.com, recruiter@example.com",
            "skills": "Python, AWS",
        }
    )
    return row


def test_empty_frame_receives_stable_columns() -> None:
    stable = stabilize_jobspy_frame(pd.DataFrame())
    assert stable.empty
    assert list(stable.columns) == list(JOBSPY_COLUMNS)


def test_pandas_missing_value_becomes_none() -> None:
    assert clean_scalar(pd.NA) is None


def test_job_type_enums_become_json_safe_canonical_values() -> None:
    frame = stabilize_jobspy_frame(
        pd.DataFrame(
            [
                {
                    **sample_row(),
                    "job_type": [JobType.INTERNSHIP, JobType.FULL_TIME],
                }
            ]
        )
    )

    record = dataframe_to_records(frame)[0]

    assert record["job_type"] == ["internship", "fulltime"]
    assert normalize_record(record).source == "indeed"
    json.dumps(record)


def test_normalize_jobspy_record() -> None:
    frame = stabilize_jobspy_frame(pd.DataFrame([sample_row()]))
    record = dataframe_to_records(frame)[0]
    job = normalize_record(record)

    assert job.source == "indeed"
    assert job.title == "Software Engineer Intern"
    assert (job.location.city, job.location.region_code, job.location.country_code) == (
        "Toronto",
        "ON",
        "CA",
    )
    assert job.date_posted == date(2026, 8, 24)
    assert job.salary is not None
    assert job.salary.currency == "CAD"
    assert job.salary.minimum == 25.0


def test_normalize_record_uses_known_country_without_overriding_explicit_country() -> None:
    ca_london = normalize_record({**sample_row(), "location": "London"}, known_country="Canada")
    uk_london = normalize_record({**sample_row(), "location": "London, UK"}, known_country="Canada")

    assert (
        ca_london.location.city,
        ca_london.location.region_code,
        ca_london.location.country_code,
    ) == ("London", "ON", "CA")
    assert (uk_london.location.city, uk_london.location.country_code) == ("London", "GB")


def test_fingerprint_uses_source_id_when_present() -> None:
    first = build_source_fingerprint("indeed", "abc123", "https://one.example/job")
    second = build_source_fingerprint("indeed", "abc123", "https://two.example/job")
    assert first == second


def test_canonical_url_removes_tracking_parameters() -> None:
    assert (
        canonicalize_url("HTTPS://Example.COM/job/123/?utm_source=x&keep=yes#section")
        == "https://example.com/job/123?keep=yes"
    )


@pytest.mark.parametrize(
    "site", ["google", "glassdoor", "zip_recruiter", "bayt", "naukri", "bdjobs"]
)
def test_removed_sources_are_rejected(site: str) -> None:
    with pytest.raises(ValueError, match="Unsupported JobSpy sources"):
        JobSpyQuery(sites=[site], search_term="software engineer")


def test_indeed_rejects_incompatible_filters() -> None:
    with pytest.raises(ValueError, match="Indeed"):
        JobSpyQuery(
            sites=["indeed"],
            search_term="software engineer",
            job_type="internship",
            hours_old=24,
        )


def test_linkedin_detail_merge_preserves_current_card_metadata() -> None:
    row = sample_row()
    row.update(
        {
            "site": "linkedin",
            "id": "li-123",
            "title": "Current title",
            "description": None,
        }
    )
    job = normalize_record(row)
    fetched_at = datetime(2026, 9, 2, tzinfo=UTC)

    merged = merge_linkedin_details(
        job,
        {
            "title": "Stale cached title",
            "description": "Cached full job description",
            "job_url_direct": "https://apply.example/jobs/123",
        },
        fetched_at=fetched_at,
    )

    assert merged.title == "Current title"
    assert merged.description == "Cached full job description"
    assert merged.direct_url == "https://apply.example/jobs/123"
    assert merged.details_fetched_at == fetched_at


def test_linkedin_detail_merge_cleans_job_type_enums_for_snapshot_payload() -> None:
    row = sample_row()
    row.update({"site": "linkedin", "id": "li-123"})
    job = normalize_record(row)

    merged = merge_linkedin_details(
        job,
        {"description": "Updated description", "job_url_direct": "https://apply.example/1"},
    )

    assert merged.description == "Updated description"
    assert merged.direct_url == "https://apply.example/1"
    json.dumps(merged.raw)


def test_default_dispatch_only_calls_indeed_and_linkedin(monkeypatch) -> None:
    calls = []

    class FakeScraper:
        def __init__(self, **kwargs):
            pass

        def scrape(self, query):
            calls.append({site.value for site in query.site_type})
            return JobResponse(
                jobs=[
                    JobPost(
                        title="Software Engineer Intern",
                        company_name="Example Co",
                        job_url="https://example.com/job",
                        location=None,
                    )
                ]
            )

    monkeypatch.setattr(dispatch, "Indeed", FakeScraper)
    monkeypatch.setattr(dispatch, "LinkedIn", FakeScraper)
    frame = dispatch.scrape_jobs(search_term="intern", country_indeed="Canada")

    assert len(calls) == 2
    assert all(sites == {"indeed", "linkedin"} for sites in calls)
    assert set(frame["site"]) == {"indeed", "linkedin"}
    assert dispatch.__all__ == ["scrape_jobs"]


def test_dispatch_passes_indeed_fields_and_linkedin_text(monkeypatch) -> None:
    from cloud.sources.jobspy.shared.model import Location

    locations = {
        "indeed": Location(city="Waterloo", state="ON", country="CA"),
        "linkedin": Location(text="Seattle, WA"),
    }

    def fake(site):
        class FakeScraper:
            def __init__(self, **kwargs):
                pass

            def scrape(self, query):
                return JobResponse(
                    jobs=[
                        JobPost(
                            title="Software Engineer Intern",
                            company_name="Example Co",
                            job_url=f"https://example.com/{site}",
                            location=locations[site],
                        )
                    ]
                )

        return FakeScraper

    monkeypatch.setattr(dispatch, "Indeed", fake("indeed"))
    monkeypatch.setattr(dispatch, "LinkedIn", fake("linkedin"))
    frame = dispatch.scrape_jobs(search_term="intern", country_indeed="Canada")
    records = {row["site"]: row for row in dataframe_to_records(stabilize_jobspy_frame(frame))}

    indeed = records["indeed"]
    assert (indeed["location_city"], indeed["location_state"], indeed["location_country"]) == (
        "Waterloo",
        "ON",
        "CA",
    )
    linkedin = records["linkedin"]
    assert linkedin["location"] == "Seattle, WA"
    assert linkedin["location_country"] is None
    # A Canadian search does not stamp Canada onto a Seattle card.
    assert normalize_record(linkedin, known_country="Canada").location.country_code == "US"


def test_linkedin_card_location_keeps_its_text() -> None:
    from bs4 import BeautifulSoup

    from cloud.sources.jobspy.linkedin import LinkedIn

    scraper = LinkedIn()
    scraper.country = "canada"
    card = BeautifulSoup(
        '<div><span class="job-search-card__location">Greater Toronto Area</span></div>',
        "html.parser",
    )
    assert scraper._get_location(card).text == "Greater Toronto Area"


def test_normalize_record_trusts_indeed_structured_fields() -> None:
    row = {
        **sample_row(),
        "location": "Waterloo, ON, CA",
        "location_city": "Waterloo",
        "location_state": "ON",
        "location_country": "CA",
    }
    job = normalize_record(row, known_country="USA")
    assert (job.location.city, job.location.region_code, job.location.country_code) == (
        "Waterloo",
        "ON",
        "CA",
    )
