from cloud.location import parse_location
from cloud.sources.jobspy.indeed.util import is_remote_job, work_mode


def _job(*, labels=(), formatted=None):
    return {
        "attributes": [{"label": label} for label in labels],
        "location": {"formatted": {"long": formatted}},
    }


def test_remote_attribute_marks_job_remote() -> None:
    assert is_remote_job(_job(labels=["Remote"], formatted="Toronto, ON"))


def test_remote_formatted_location_marks_job_remote() -> None:
    assert is_remote_job(_job(formatted="Remote"))


def test_hybrid_is_not_remote() -> None:
    assert not is_remote_job(_job(labels=["Hybrid work"], formatted="Hybrid remote in Toronto, ON"))


def test_plain_place_is_not_remote() -> None:
    assert not is_remote_job(_job(formatted="Austin, TX"))
    assert not is_remote_job({})


def test_remote_text_parses_as_remote_without_country() -> None:
    location = parse_location("Remote")
    assert location.normalized == "remote"
    assert location.country_code is None


def test_work_mode_comes_from_indeed_attributes() -> None:
    assert work_mode(_job(labels=["Hybrid work"])) == "hybrid"
    assert work_mode(_job(labels=["Remote"])) == "remote"
    assert work_mode(_job(labels=["In-person"])) == "onsite"
    assert work_mode(_job(labels=["Internship"], formatted="Remote")) is None


def test_hybrid_attribute_wins_over_remote_attribute() -> None:
    job = _job(labels=["Remote", "Hybrid work"], formatted="Toronto, ON")
    assert work_mode(job) == "hybrid"
    assert not is_remote_job(job)
