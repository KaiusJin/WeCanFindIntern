"""The desktop feed allowlists match what intern-ingestion-pipeline publishes."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from wecanfindintern.catalog.features.sync_feed.package import (
    JOB_FIELDS,
    SOURCE_FIELDS,
    decode_package,
    encode_package,
)

# The pipeline checkout sits next to this repository during development.
PIPELINE_JOB_FEED = (
    Path(__file__).resolve().parents[4].parent
    / "intern-ingestion-pipeline"
    / "ingestion_domain"
    / "job_feed.py"
)


def _module_lists(path: Path) -> dict[str, list[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"JOB_FIELDS", "SOURCE_FIELDS"}
    }


@pytest.mark.skipif(not PIPELINE_JOB_FEED.exists(), reason="pipeline checkout not present")
def test_field_lists_match_the_pipeline() -> None:
    pipeline = _module_lists(PIPELINE_JOB_FEED)

    assert pipeline["JOB_FIELDS"] == JOB_FIELDS
    assert pipeline["SOURCE_FIELDS"] == SOURCE_FIELDS


def test_field_lists_have_no_duplicates_or_row_keys() -> None:
    assert len(JOB_FIELDS) == len(set(JOB_FIELDS))
    assert len(SOURCE_FIELDS) == len(set(SOURCE_FIELDS))
    # job_id, sources and deleted are row envelope keys, not projected job columns.
    assert not {"job_id", "sources", "deleted"} & set(JOB_FIELDS)


def test_package_round_trips_a_feed_row_and_a_tombstone() -> None:
    row = {
        "job_id": "6f1c1f5e-0000-4000-8000-000000000001",
        **dict.fromkeys(JOB_FIELDS),
        "title": "Software Engineer Intern",
        "description": "## About\n\n- Python\n  - FastAPI",
        "sources": [
            {
                **dict.fromkeys(SOURCE_FIELDS),
                "source": "greenhouse",
                "source_url": "https://example.com/jobs/1",
                "source_fingerprint": "\\x" + "ab" * 32,
            }
        ],
    }
    tombstone = {"job_id": "6f1c1f5e-0000-4000-8000-000000000002", "deleted": True}

    data, package = encode_package([row, tombstone], "deltas", 3)

    assert package["key"] == f"deltas/jobs-3-{package['sha256']}.json.gz"
    assert decode_package(data, package) == [row, tombstone]


def test_decode_rejects_a_tampered_package() -> None:
    data, package = encode_package([], "snapshots", 1)

    with pytest.raises(ValueError, match="SHA-256"):
        decode_package(data + b"x", package)
