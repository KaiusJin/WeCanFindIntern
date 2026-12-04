from cloud.location import is_remote
from cloud.sources.jobspy.shared.model import CompensationInterval, JobType, Compensation
from cloud.sources.jobspy.shared.util import get_enum_from_job_type

# Indeed's attribute labels for a job's work mode.
REMOTE_ATTRIBUTES = frozenset({"remote", "fully remote", "temporarily remote", "work from home"})
ONSITE_ATTRIBUTES = frozenset({"in-person", "in person", "on-site", "onsite"})


def get_job_type(attributes: list) -> list[JobType]:
    """
    Parses the attributes to get list of job types
    :param attributes:
    :return: list of JobType
    """
    job_types: list[JobType] = []
    for attribute in attributes:
        job_type_str = attribute["label"].replace("-", "").replace(" ", "").lower()
        job_type = get_enum_from_job_type(job_type_str)
        if job_type:
            job_types.append(job_type)
    return job_types


def get_compensation(compensation: dict) -> Compensation | None:
    """
    Parses the job to get compensation
    :param compensation:
    :return: compensation object
    """
    if not compensation["baseSalary"] and not compensation["estimated"]:
        return None
    comp = (
        compensation["baseSalary"]
        if compensation["baseSalary"]
        else compensation["estimated"]["baseSalary"]
    )
    if not comp:
        return None
    interval = get_compensation_interval(comp["unitOfWork"])
    if not interval:
        return None
    min_range = comp["range"].get("min")
    max_range = comp["range"].get("max")
    return Compensation(
        interval=interval,
        min_amount=int(min_range) if min_range is not None else None,
        max_amount=int(max_range) if max_range is not None else None,
        currency=(
            compensation["estimated"]["currencyCode"]
            if compensation["estimated"]
            else compensation["currencyCode"]
        ),
    )


def _labels(job: dict) -> set[str]:
    return {
        (attribute.get("label") or "").strip().casefold()
        for attribute in job.get("attributes") or []
    }


def work_mode(job: dict) -> str | None:
    """The work mode Indeed's own attributes state: remote, hybrid, onsite or None."""
    labels = _labels(job)
    if any("hybrid" in label for label in labels):
        return "hybrid"
    if labels & REMOTE_ATTRIBUTES:
        return "remote"
    if labels & ONSITE_ATTRIBUTES:
        return "onsite"
    return None


def is_remote_job(job: dict) -> bool:
    """Indeed marks a remote job with a remote attribute or a "Remote" location.

    A hybrid job is not remote. The description is not read: mentioning
    remote work there does not make the job remote.
    """
    mode = work_mode(job)
    formatted = ((job.get("location") or {}).get("formatted") or {}).get("long")
    return mode == "remote" or (mode is None and is_remote(formatted))


def get_compensation_interval(interval: str) -> CompensationInterval:
    interval_mapping = {
        "DAY": "DAILY",
        "YEAR": "YEARLY",
        "HOUR": "HOURLY",
        "WEEK": "WEEKLY",
        "MONTH": "MONTHLY",
    }
    mapped_interval = interval_mapping.get(interval.upper(), None)
    if mapped_interval and mapped_interval in CompensationInterval.__members__:
        return CompensationInterval[mapped_interval]
    else:
        raise ValueError(f"Unsupported interval: {interval}")
