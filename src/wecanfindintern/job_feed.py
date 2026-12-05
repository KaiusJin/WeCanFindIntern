"""Public feed v1. These allowlists also define the desktop import boundary.

The source of truth is ``ingestion_domain/job_feed.py`` in intern-ingestion-pipeline,
which publishes the feed. Keep the two field lists identical.

Each published row is ``{"job_id": <uuid>, **JOB_FIELDS, "sources": [SOURCE_FIELDS...]}``;
a removed job is ``{"job_id": <uuid>, "deleted": true}``.
"""

import gzip
import hashlib
import json

JOB_FIELDS = [
    "title",
    "company_name",
    "company_normalized",
    "location_text",
    "city",
    "region_code",
    "country_code",
    "work_mode",
    "job_category",
    "job_subcategories",
    "skill_tags",
    "date_posted",
    "published_sort_at",
    "description",
    "salary_min",
    "salary_max",
    "recruiting_season",
    "recruiting_year",
]
SOURCE_FIELDS = [
    "source",
    "source_job_id",
    "source_url",
    "direct_url",
    "source_fingerprint",
]


def encode_package(rows, folder, version):
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    data = gzip.compress(payload.encode(), mtime=0)
    digest = hashlib.sha256(data).hexdigest()
    return data, {
        "key": f"{folder}/jobs-{version}-{digest}.json.gz",
        "version": version,
        "count": len(rows),
        "bytes": len(data),
        "sha256": digest,
    }


def decode_package(data, package):
    if len(data) != package["bytes"] or hashlib.sha256(data).hexdigest() != package["sha256"]:
        raise ValueError("Public job package failed size or SHA-256 verification")
    rows = json.loads(gzip.decompress(data))
    if not isinstance(rows, list) or len(rows) != package["count"]:
        raise ValueError("Public job package record count mismatch")
    return rows
