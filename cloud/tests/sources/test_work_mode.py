"""Work mode: the source's own field, then a Remote location, then the description."""

import pytest

from cloud.location import parse_location, remote_location
from cloud.sources.jobspy.adapter import normalize_record
from cloud.sources.work_mode import source_work_mode
from wecanfindintern.domain.jobs import derive_work_mode
from wecanfindintern.domain.normalized_job import NormalizedJob, WorkMode


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("remote", WorkMode.REMOTE),
        ("OnSite", WorkMode.ONSITE),
        ("on-site", WorkMode.ONSITE),
        ("Hybrid", WorkMode.HYBRID),
        ("unspecified", None),
        ("onsite_or_remote", None),
        (None, None),
    ],
)
def test_source_work_mode(value, expected):
    assert source_work_mode(value) is expected


def _job(**values) -> NormalizedJob:
    return NormalizedJob(
        source_fingerprint="f",
        source="lever",
        source_url="https://example.com/1",
        title="Software Engineer Intern",
        **values,
    )


def test_source_mode_wins_over_a_remote_location():
    job = _job(work_mode=WorkMode.HYBRID, location=remote_location())
    assert derive_work_mode(job) is WorkMode.HYBRID


def test_remote_location_wins_over_the_description():
    job = _job(location=remote_location(), description="Hybrid schedule, 3 days in office.")
    assert derive_work_mode(job) is WorkMode.REMOTE


def test_description_is_the_last_resort():
    job = _job(location=parse_location("Toronto, ON"), description="This is a hybrid role.")
    assert derive_work_mode(job) is WorkMode.HYBRID
    assert derive_work_mode(_job(location=parse_location("Toronto, ON"))) is WorkMode.UNKNOWN


def test_indeed_work_mode_column_reaches_the_job():
    record = {
        "site": "indeed",
        "job_url": "https://example.com/job/1",
        "title": "Software Engineer Intern",
        "location": "Toronto, ON, CA",
        "work_mode": "hybrid",
    }
    assert normalize_record(record).work_mode is WorkMode.HYBRID
