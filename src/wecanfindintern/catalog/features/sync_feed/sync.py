"""Pull public packages over HTTPS and commit verified batches to catalog.sqlite3."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from wecanfindintern.catalog.cache import invalidate_facets_cache
from wecanfindintern.catalog.features.sync_feed.package import decode_package
from wecanfindintern.db.helpers import (
    dumps_json,
    format_date,
    format_dt,
    in_clause,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_BACKGROUND, SqliteStore

BATCH_SIZE = 250


def _decode_fingerprint(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str):
        cleaned = value[2:] if value.startswith(("\\x", "0x")) else value
        return bytes.fromhex(cleaned)
    raise ValueError(f"Unsupported source_fingerprint type: {type(value).__name__}")


def _upsert_one(
    conn: sqlite3.Connection, row: dict[str, Any], *, sync_generation: int, now: str
) -> None:
    key = str(UUID(str(row["job_id"])))
    sources = row.get("sources") or []
    subcats = list(row.get("job_subcategories") or [])
    skills = list(row.get("skill_tags") or [])
    subcats_json = dumps_json(subcats)
    skills_json = dumps_json(skills)
    skills_text = " ".join(skills)
    date_posted = format_date(row.get("date_posted"))
    published_sort_at = format_dt(row.get("published_sort_at")) or now
    salary_min = float(row["salary_min"]) if row.get("salary_min") is not None else None
    salary_max = float(row["salary_max"]) if row.get("salary_max") is not None else None

    # Update sync_generation unconditionally so snapshot pruning keeps unchanged rows,
    # while only touching updated_at / content columns when content actually changed
    # (so the recommendation queue trigger does not re-queue unchanged rows).
    existing = conn.execute(
        """SELECT id, title, company_name, company_normalized, location_text, city,
                  region_code, country_code, work_mode, job_category,
                  job_subcategories, skill_tags, date_posted, published_sort_at,
                  description, salary_min, salary_max, recruiting_season,
                  recruiting_year, source_count
        FROM jobs WHERE job_id = ?;""",
        (key,),
    ).fetchone()

    incoming_tuple = (
        row.get("title"),
        row.get("company_name"),
        row.get("company_normalized") or "",
        row.get("location_text"),
        row.get("city"),
        row.get("region_code"),
        row.get("country_code"),
        row.get("work_mode") or "unknown",
        row.get("job_category") or "other",
        subcats_json,
        skills_json,
        date_posted,
        published_sort_at,
        row.get("description"),
        salary_min,
        salary_max,
        row.get("recruiting_season"),
        row.get("recruiting_year"),
        len(sources),
    )

    if existing is None:
        cur = conn.execute(
            """INSERT INTO jobs (
                job_id, title, company_name, company_normalized, location_text, city,
                region_code, country_code, work_mode, job_category,
                job_subcategories, skill_tags, skill_tags_text, date_posted,
                published_sort_at, description, salary_min, salary_max,
                recruiting_season, recruiting_year, source_count,
                sync_generation, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            RETURNING id;""",
            (
                key,
                *incoming_tuple[:11],
                skills_text,
                *incoming_tuple[11:],
                sync_generation,
                now,
                now,
            ),
        )
        local_id = cur.fetchone()["id"]
        tags_changed = True
    else:
        local_id = existing["id"]
        existing_tuple = (
            existing["title"],
            existing["company_name"],
            existing["company_normalized"],
            existing["location_text"],
            existing["city"],
            existing["region_code"],
            existing["country_code"],
            existing["work_mode"],
            existing["job_category"],
            existing["job_subcategories"],
            existing["skill_tags"],
            existing["date_posted"],
            existing["published_sort_at"],
            existing["description"],
            existing["salary_min"],
            existing["salary_max"],
            existing["recruiting_season"],
            existing["recruiting_year"],
            existing["source_count"],
        )
        if existing_tuple != incoming_tuple:
            conn.execute(
                """UPDATE jobs SET
                    title=?, company_name=?, company_normalized=?, location_text=?, city=?,
                    region_code=?, country_code=?, work_mode=?, job_category=?,
                    job_subcategories=?, skill_tags=?, skill_tags_text=?, date_posted=?,
                    published_sort_at=?, description=?, salary_min=?, salary_max=?,
                    recruiting_season=?, recruiting_year=?, source_count=?,
                    sync_generation=?, updated_at=?
                WHERE id = ?;""",
                (
                    *incoming_tuple[:11],
                    skills_text,
                    *incoming_tuple[11:],
                    sync_generation,
                    now,
                    local_id,
                ),
            )
            tags_changed = True
        else:
            conn.execute(
                "UPDATE jobs SET sync_generation = ? WHERE id = ?;",
                (sync_generation, local_id),
            )
            tags_changed = False

    if tags_changed:
        conn.execute("DELETE FROM job_skill_tags WHERE job_id = ?;", (local_id,))
        if skills:
            conn.executemany(
                "INSERT OR IGNORE INTO job_skill_tags (job_id, tag) VALUES (?, ?);",
                [(local_id, tag) for tag in skills],
            )
        conn.execute("DELETE FROM job_subcategories WHERE job_id = ?;", (local_id,))
        if subcats:
            conn.executemany(
                "INSERT OR IGNORE INTO job_subcategories (job_id, subcategory) VALUES (?, ?);",
                [(local_id, subcat) for subcat in subcats],
            )

    # Replace job_sources only when they differ from stored rows; take over any source
    # moved here from another job.
    decoded_sources = [
        (
            src["source"],
            src.get("source_job_id"),
            src["source_url"],
            src.get("direct_url"),
            _decode_fingerprint(src["source_fingerprint"]),
        )
        for src in sources
    ]
    existing_sources = conn.execute(
        """SELECT source, source_job_id, source_url, direct_url, source_fingerprint
        FROM job_sources WHERE job_id = ? ORDER BY id;""",
        (local_id,),
    ).fetchall()
    existing_source_tuples = [
        (
            item["source"],
            item["source_job_id"],
            item["source_url"],
            item["direct_url"],
            bytes(item["source_fingerprint"]),
        )
        for item in existing_sources
    ]
    if existing_source_tuples != decoded_sources:
        for src_name, src_job_id, _url, _direct, fp in decoded_sources:
            conn.execute("DELETE FROM job_sources WHERE source_fingerprint = ?;", (fp,))
            if src_job_id is not None:
                conn.execute(
                    "DELETE FROM job_sources WHERE source = ? AND source_job_id = ?;",
                    (src_name, src_job_id),
                )
        conn.execute("DELETE FROM job_sources WHERE job_id = ?;", (local_id,))
        if decoded_sources:
            conn.executemany(
                """INSERT INTO job_sources (
                    job_id, source, source_job_id, source_url, direct_url,
                    source_fingerprint, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
                [(local_id, *item, now, now) for item in decoded_sources],
            )


async def apply_package(
    store: SqliteStore,
    rows: list[dict[str, Any]],
    package: dict[str, Any],
    *,
    snapshot: bool,
    batch_size: int = BATCH_SIZE,
) -> int:
    """Commit one verified feed package in small batches to avoid holding the SQLite write lock."""

    version = int(package["version"])
    keys = [str(UUID(str(row["job_id"]))) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate job identity in package")

    # Pre-check cursor before writing any batch.
    def _check_cursor(conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT version FROM public_job_sync WHERE singleton = 1;").fetchone()
        return int(row["version"]) if row else 0

    cursor = await store.read(_check_cursor)
    if cursor >= version:
        return 0
    if not snapshot and int(package["from_version"]) != cursor:
        raise ValueError("Delta does not follow the committed cursor")

    upserts: list[dict[str, Any]] = []
    deleted: list[str] = []
    for row in rows:
        if row.get("deleted"):
            if snapshot:
                raise ValueError("Unexpected tombstone in snapshot")
            deleted.append(str(UUID(str(row["job_id"]))))
        else:
            upserts.append(row)

    now = utc_now_iso()
    for start in range(0, len(upserts), batch_size):
        batch = upserts[start : start + batch_size]

        def _write_batch(conn: sqlite3.Connection, items: list[dict[str, Any]] = batch) -> None:
            for item in items:
                _upsert_one(conn, item, sync_generation=version, now=now)

        await store.write(_write_batch, priority=WRITE_PRIORITY_BACKGROUND)
        await asyncio.sleep(0)

    # Final small transaction: prune deleted/absent rows and advance sync cursor atomically.
    def _finalize(conn: sqlite3.Connection) -> int:
        current = conn.execute(
            "SELECT version FROM public_job_sync WHERE singleton = 1;"
        ).fetchone()
        current_ver = int(current["version"]) if current else 0
        if current_ver >= version:
            return 0
        if not snapshot and int(package["from_version"]) != current_ver:
            raise ValueError("Delta does not follow the committed cursor")
        if snapshot:
            conn.execute("DELETE FROM jobs WHERE sync_generation <> ?;", (version,))
        elif deleted:
            for idx in range(0, len(deleted), 500):
                clause, params = in_clause(deleted[idx : idx + 500])
                conn.execute(f"DELETE FROM jobs WHERE job_id IN {clause};", params)
        conn.execute(
            "UPDATE public_job_sync SET version = ?, synced_at = ? WHERE singleton = 1;",
            (version, utc_now_iso()),
        )
        return len(rows)

    applied = await store.write(_finalize, priority=WRITE_PRIORITY_BACKGROUND)
    if applied:
        invalidate_facets_cache()
    return applied


async def _download(
    client: httpx.AsyncClient, base: str, package: dict[str, Any], cache: Path, folder: str
) -> tuple[list[dict[str, Any]], Path]:
    digest = package["sha256"]
    if len(digest) != 64 or len(bytes.fromhex(digest)) != 32:
        raise ValueError("Invalid package digest")
    key = f"{folder}/jobs-{int(package['version'])}-{digest}.json.gz"
    if package["key"] != key:
        raise ValueError("Invalid package path")
    path = cache / f"{digest}.part"
    size = package["bytes"]
    offset = path.stat().st_size if path.exists() else 0
    if offset > size:
        path.unlink()
        offset = 0
    if offset != size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        async with client.stream("GET", f"{base}/{key}", headers=headers) as response:
            response.raise_for_status()
            append = response.status_code == 206
            if (
                append
                and response.headers.get("Content-Range") != f"bytes {offset}-{size - 1}/{size}"
            ):
                path.unlink(missing_ok=True)
                raise ValueError("Unexpected package byte range")
            with path.open("ab" if append else "wb") as stream:
                async for chunk in response.aiter_bytes():
                    stream.write(chunk)
                    if stream.tell() > size:
                        raise ValueError("Downloaded package exceeds declared size")

    if path.stat().st_size < size:
        raise OSError("Incomplete public job download; saved for resume")

    def verify() -> list[dict[str, Any]]:
        try:
            return decode_package(path.read_bytes(), package)
        except Exception:
            path.unlink(missing_ok=True)
            raise

    return await asyncio.to_thread(verify), path


async def sync_feed(
    manifest_url: str, cache: Path, *, catalog_store: SqliteStore
) -> dict[str, Any]:
    if not manifest_url:
        raise ValueError("Configure WCFI_PUBLIC_JOBS_MANIFEST_URL for public job sync")
    if urlsplit(manifest_url).scheme != "https":
        raise ValueError("The public job manifest requires HTTPS")
    cache.mkdir(parents=True, exist_ok=True)
    base = manifest_url.rsplit("/", 1)[0]
    async with httpx.AsyncClient(timeout=60, headers={"Accept-Encoding": "identity"}) as client:
        response = await client.get(manifest_url, headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        manifest = response.json()
        target = int(manifest["version"])
        snapshot = manifest["snapshot"]
        if manifest["format"] != 1 or int(snapshot["version"]) != target or target < 1:
            raise ValueError("Unsupported or inconsistent public job manifest")

        def _read_cursor(conn: sqlite3.Connection) -> int:
            row = conn.execute(
                "SELECT version FROM public_job_sync WHERE singleton = 1;"
            ).fetchone()
            return int(row["version"]) if row else 0

        cursor = await catalog_store.read(_read_cursor)
        applied = 0
        deltas = {int(p["from_version"]): p for p in manifest["deltas"]}
        while cursor < target:
            delta = deltas.get(cursor) if cursor else None
            if delta and cursor < int(delta["version"]) <= target:
                try:
                    rows, path = await _download(client, base, delta, cache, "deltas")
                except httpx.HTTPStatusError as error:
                    if error.response.status_code not in (404, 410):
                        raise
                except ValueError:
                    pass  # A corrupt delta can be repaired by the verified current snapshot.
                else:
                    applied += await apply_package(
                        catalog_store, rows, delta, snapshot=False
                    )
                    cursor = int(delta["version"])
                    path.unlink(missing_ok=True)
                    continue
            rows, path = await _download(client, base, snapshot, cache, "snapshots")
            applied += await apply_package(catalog_store, rows, snapshot, snapshot=True)
            cursor = target
            path.unlink(missing_ok=True)
    for stale in cache.glob("*.part"):
        stale.unlink(missing_ok=True)
    return {"status": "success", "version": cursor, "records_applied": applied}
