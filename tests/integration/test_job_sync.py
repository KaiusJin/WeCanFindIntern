"""Feed packages are mirrored into the desktop catalog.sqlite3 job tables."""

from __future__ import annotations

import sqlite3
from uuid import uuid4

import pytest

from wecanfindintern.catalog.features.sync_feed.package import JOB_FIELDS
from wecanfindintern.catalog.features.sync_feed.sync import apply_package
from wecanfindintern.db.helpers import new_uuid, utc_now_iso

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
        "source_fingerprint": "\\x" + (byte * 32)[:64],
    }


async def apply(database, rows, version, *, snapshot, from_version=None):
    package = {"version": version, "from_version": from_version}
    return await apply_package(database.catalog, rows, package, snapshot=snapshot)


def query_catalog(database, sql, params=()):
    return database.catalog.read_sync(lambda c: c.execute(sql, params).fetchall())


def reset_cursor(database):
    database.catalog.write_sync(
        lambda c: c.execute("UPDATE public_job_sync SET version=0, synced_at=NULL;")
    )


def test_snapshot_inserts_jobs_and_sources(database, run):
    reset_cursor(database)
    first, second = str(uuid4()), str(uuid4())

    applied = run(
        apply(database, [feed_row(first), feed_row(second, title="Data Intern")], 1, snapshot=True)
    )

    assert applied == 2
    rows = query_catalog(
        database,
        "SELECT job_id, title, salary_max, source_count, description FROM jobs ORDER BY title;",
    )
    assert [(r["title"], float(r["salary_max"]), r["source_count"]) for r in rows] == [
        ("Data Intern", 45.5, 1),
        ("Software Engineer Intern", 45.5, 1),
    ]
    assert rows[0]["description"] == "## About\n\n- Python\n  - FastAPI"
    fp_rows = query_catalog(
        database,
        "SELECT hex(source_fingerprint) AS fp FROM job_sources s "
        "JOIN jobs j ON j.id = s.job_id WHERE j.job_id = ?;",
        (first,),
    )
    assert fp_rows[0]["fp"].lower() == (first.replace("-", "") * 2)[:64]
    sync_row = query_catalog(
        database, "SELECT version, synced_at FROM public_job_sync WHERE singleton = 1;"
    )[0]
    assert sync_row["version"] == 1
    assert sync_row["synced_at"] is not None


def test_delta_updates_moves_sources_and_deletes(database, run):
    reset_cursor(database)
    keep, gone = str(uuid4()), str(uuid4())
    run(
        apply(
            database,
            [
                feed_row(keep, sources=[source("lever", "k1", "bb")]),
                feed_row(gone, sources=[source("ashby", "g1", "cc")]),
            ],
            1,
            snapshot=True,
        )
    )
    now = utc_now_iso()
    tracker_id = database.user.write_sync(
        lambda c: c.execute(
            "INSERT INTO application_tracker "
            "(public_id, job_id, company_name, title, created_at, updated_at) "
            "VALUES (?, ?, 'Acme', 'Intern', ?, ?) RETURNING id;",
            (new_uuid(), gone, now, now),
        ).fetchone()["id"]
    )

    moved = feed_row(
        keep,
        title="Backend Intern",
        sources=[source("lever", "k1", "bb"), source("ashby", "g1", "cc")],
    )
    run(
        apply(
            database,
            [moved, {"job_id": gone, "deleted": True}],
            2,
            snapshot=False,
            from_version=1,
        )
    )

    jobs_left = query_catalog(database, "SELECT job_id, title, source_count FROM jobs;")
    assert [(r["job_id"], r["title"], r["source_count"]) for r in jobs_left] == [
        (keep, "Backend Intern", 2)
    ]
    assert query_catalog(database, "SELECT count(*) AS c FROM job_sources;")[0]["c"] == 2
    # The tracker entry in user.sqlite3 survives with its own copy independently.
    tracker_row = database.user.read_sync(
        lambda c: c.execute(
            "SELECT title FROM application_tracker WHERE id = ?;", (tracker_id,)
        ).fetchone()
    )
    assert tracker_row["title"] == "Intern"


def test_snapshot_deletes_jobs_missing_from_it(database, run):
    reset_cursor(database)
    old, current = str(uuid4()), str(uuid4())
    run(apply(database, [feed_row(old), feed_row(current)], 1, snapshot=True))

    run(apply(database, [feed_row(current)], 5, snapshot=True))

    assert [r["job_id"] for r in query_catalog(database, "SELECT job_id FROM jobs;")] == [current]
    assert query_catalog(database, "SELECT version FROM public_job_sync;")[0]["version"] == 5


def test_unchanged_row_is_not_rewritten(database, run):
    reset_cursor(database)
    key = str(uuid4())
    run(apply(database, [feed_row(key)], 1, snapshot=True))
    before = query_catalog(database, "SELECT updated_at FROM jobs WHERE job_id = ?;", (key,))
    synced_before = query_catalog(database, "SELECT synced_at FROM public_job_sync;")[0][
        "synced_at"
    ]

    run(apply(database, [feed_row(key)], 2, snapshot=False, from_version=1))

    assert (
        query_catalog(database, "SELECT updated_at FROM jobs WHERE job_id = ?;", (key,)) == before
    )
    assert query_catalog(database, "SELECT count(*) AS c FROM job_sources;")[0]["c"] == 1
    synced_after = query_catalog(database, "SELECT synced_at FROM public_job_sync;")[0]["synced_at"]
    assert synced_after >= synced_before


def test_stale_package_is_ignored(database, run):
    reset_cursor(database)
    run(apply(database, [feed_row(str(uuid4()))], 3, snapshot=True))
    synced_before = query_catalog(database, "SELECT synced_at FROM public_job_sync;")

    assert run(apply(database, [feed_row(str(uuid4()))], 3, snapshot=True)) == 0
    assert query_catalog(database, "SELECT count(*) AS c FROM jobs;")[0]["c"] == 1
    assert query_catalog(database, "SELECT synced_at FROM public_job_sync;") == synced_before


def test_failed_package_rolls_back_jobs_cursor_and_sync_time(database, run):
    reset_cursor(database)
    key = str(uuid4())
    run(apply(database, [feed_row(key)], 1, snapshot=True))
    before = query_catalog(database, "SELECT version, synced_at FROM public_job_sync;")
    invalid = feed_row(str(uuid4()))
    invalid["title"] = None

    with pytest.raises(sqlite3.IntegrityError):
        run(
            apply(
                database,
                [feed_row(key, title="Should roll back"), invalid],
                2,
                snapshot=False,
                from_version=1,
            )
        )

    assert [r["title"] for r in query_catalog(database, "SELECT title FROM jobs;")] == [
        "Software Engineer Intern"
    ]
    assert query_catalog(database, "SELECT version, synced_at FROM public_job_sync;") == before
