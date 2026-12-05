"""Feed packages are mirrored into the desktop job tables."""

from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest

from tests.integration.conftest import TEST_DATABASE_URL
from wecanfindintern.desktop.job_sync import apply_package
from wecanfindintern.job_feed import JOB_FIELDS

pytestmark = pytest.mark.db


def feed_row(job_id: str, *, title: str = "Software Engineer Intern", sources=None) -> dict:
    return {
        "job_id": job_id,
        **dict.fromkeys(JOB_FIELDS),
        "title": title,
        "company_name": "Acme Inc.",
        "company_normalized": "acme",
        "location_text": "Toronto, Ontario, Canada",
        "city": "Toronto",
        "region_code": "ON",
        "country_code": "CA",
        "work_mode": "hybrid",
        "job_category": "software_engineering",
        "job_subcategories": ["backend"],
        "skill_tags": ["python"],
        "date_posted": "2026-12-01",
        "published_sort_at": "2026-12-01T00:00:00+00:00",
        "description": "## About\n\n- Python\n  - FastAPI",
        "salary_min": 30,
        "salary_max": 45.5,
        "recruiting_season": "summer",
        "recruiting_year": 2027,
        "sources": sources
        if sources is not None
        else [source("greenhouse", job_id[:8], job_id.replace("-", "") * 2)],
    }


def source(name: str, source_job_id: str, byte: str) -> dict:
    return {
        "source": name,
        "source_job_id": source_job_id,
        "source_url": f"https://example.com/{name}/{source_job_id}",
        "direct_url": None,
        # Two hex digits repeat into 32 bytes; a longer value is used as given.
        "source_fingerprint": "\\x" + (byte * 32)[:64],
    }


async def apply(rows, version, *, snapshot, from_version=None):
    async with await psycopg.AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) as db:
        package = {"version": version, "from_version": from_version}
        return await apply_package(db, rows, package, snapshot=snapshot)


def query(sql, params=()):
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        return connection.execute(sql, params).fetchall()


def reset_cursor():
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        connection.execute("UPDATE public_job_sync SET version=0, synced_at=NULL")


def test_snapshot_inserts_jobs_and_sources(database, run):
    reset_cursor()
    first, second = str(uuid4()), str(uuid4())

    applied = run(apply([feed_row(first), feed_row(second, title="Data Intern")], 1, snapshot=True))

    assert applied == 2
    rows = query(
        "SELECT job_id::text, title, salary_max, source_count, description FROM jobs ORDER BY title"
    )
    assert [(r[1], float(r[2]), r[3]) for r in rows] == [
        ("Data Intern", 45.5, 1),
        ("Software Engineer Intern", 45.5, 1),
    ]
    assert rows[0][4] == "## About\n\n- Python\n  - FastAPI"
    fingerprint = query(
        "SELECT encode(source_fingerprint, 'hex') FROM job_sources s "
        "JOIN jobs j ON j.id=s.job_id WHERE j.job_id=%s",
        (first,),
    )
    assert fingerprint == [((first.replace("-", "") * 2)[:64],)]
    assert query("SELECT version FROM public_job_sync") == [(1,)]
    assert query("SELECT synced_at IS NOT NULL FROM public_job_sync") == [(True,)]


def test_delta_updates_moves_sources_and_deletes(database, run):
    reset_cursor()
    keep, gone = str(uuid4()), str(uuid4())
    run(
        apply(
            [
                feed_row(keep, sources=[source("lever", "k1", "bb")]),
                feed_row(gone, sources=[source("ashby", "g1", "cc")]),
            ],
            1,
            snapshot=True,
        )
    )
    tracker_job = query(
        "INSERT INTO application_tracker (job_id, company_name, title) "
        "VALUES (%s, 'Acme', 'Intern') RETURNING id",
        (gone,),
    )

    # The source of the removed job moves to the kept job, which also gets a new title.
    moved = feed_row(
        keep,
        title="Backend Intern",
        sources=[source("lever", "k1", "bb"), source("ashby", "g1", "cc")],
    )
    run(apply([moved, {"job_id": gone, "deleted": True}], 2, snapshot=False, from_version=1))

    assert query("SELECT job_id::text, title, source_count FROM jobs") == [
        (keep, "Backend Intern", 2)
    ]
    assert query("SELECT count(*) FROM job_sources") == [(2,)]
    # The tracker entry survives with its own copy and no job link.
    assert query(
        "SELECT job_id, title FROM application_tracker WHERE id=%s", (tracker_job[0][0],)
    ) == [(None, "Intern")]


def test_snapshot_deletes_jobs_missing_from_it(database, run):
    reset_cursor()
    old, current = str(uuid4()), str(uuid4())
    run(apply([feed_row(old), feed_row(current)], 1, snapshot=True))

    run(apply([feed_row(current)], 5, snapshot=True))

    assert query("SELECT job_id::text FROM jobs") == [(current,)]
    assert query("SELECT version FROM public_job_sync") == [(5,)]


def test_unchanged_row_is_not_rewritten(database, run):
    reset_cursor()
    key = str(uuid4())
    run(apply([feed_row(key)], 1, snapshot=True))
    before = query("SELECT updated_at FROM jobs WHERE job_id=%s", (key,))
    synced_before = query("SELECT synced_at FROM public_job_sync")[0][0]

    run(apply([feed_row(key)], 2, snapshot=False, from_version=1))

    assert query("SELECT updated_at FROM jobs WHERE job_id=%s", (key,)) == before
    assert query("SELECT count(*) FROM job_sources") == [(1,)]
    assert query("SELECT synced_at FROM public_job_sync")[0][0] > synced_before


def test_stale_package_is_ignored(database, run):
    reset_cursor()
    run(apply([feed_row(str(uuid4()))], 3, snapshot=True))
    synced_before = query("SELECT synced_at FROM public_job_sync")

    assert run(apply([feed_row(str(uuid4()))], 3, snapshot=True)) == 0
    assert query("SELECT count(*) FROM jobs") == [(1,)]
    assert query("SELECT synced_at FROM public_job_sync") == synced_before


def test_failed_package_rolls_back_jobs_cursor_and_sync_time(database, run):
    reset_cursor()
    key = str(uuid4())
    run(apply([feed_row(key)], 1, snapshot=True))
    before = query("SELECT version, synced_at FROM public_job_sync")
    invalid = feed_row(str(uuid4()))
    invalid["title"] = None

    with pytest.raises(psycopg.errors.NotNullViolation):
        run(
            apply(
                [feed_row(key, title="Should roll back"), invalid],
                2,
                snapshot=False,
                from_version=1,
            )
        )

    assert query("SELECT title FROM jobs") == [("Software Engineer Intern",)]
    assert query("SELECT version, synced_at FROM public_job_sync") == before
