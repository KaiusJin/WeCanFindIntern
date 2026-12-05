"""Pull public packages over HTTPS and commit each verified package with its cursor."""

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import psycopg
from psycopg.types.json import Jsonb

from wecanfindintern.job_feed import JOB_FIELDS, SOURCE_FIELDS, decode_package


def _columns(fields):
    return ", ".join(fields)


def _updates(fields):
    return ", ".join(f"{field}=excluded.{field}" for field in fields)


_JOB_COLUMNS = [*JOB_FIELDS, "source_count"]
# An unchanged row is left alone so it does not re-queue recommendation indexing.
_UPSERT_JOB = f"""
    INSERT INTO jobs (job_id, {_columns(_JOB_COLUMNS)})
    SELECT %s, {_columns(_JOB_COLUMNS)} FROM jsonb_populate_record(NULL::jobs, %s)
    ON CONFLICT(job_id) DO UPDATE SET {_updates(_JOB_COLUMNS)}, updated_at=now()
    WHERE ({_columns(f"jobs.{field}" for field in _JOB_COLUMNS)})
          IS DISTINCT FROM ({_columns(f"excluded.{field}" for field in _JOB_COLUMNS)})
    RETURNING id
"""
_INSERT_SOURCES = f"""
    INSERT INTO job_sources (job_id, {_columns(SOURCE_FIELDS)})
    SELECT %s, {_columns(SOURCE_FIELDS)}
    FROM jsonb_populate_recordset(NULL::job_sources, %s)
"""


async def _upsert(db, row):
    key = UUID(row["job_id"])
    sources = row["sources"]
    job = {field: row.get(field) for field in JOB_FIELDS}
    job["source_count"] = len(sources)
    upserted = await (await db.execute(_UPSERT_JOB, (key, Jsonb(job)))).fetchone()
    if upserted is None:
        upserted = await (
            await db.execute("SELECT id FROM jobs WHERE job_id=%s", (key,))
        ).fetchone()
    (job_id,) = upserted
    # job_sources holds nothing local, so it is replaced. A source that moved here from
    # another job is taken over; that job arrives in the same package with its new list.
    await db.execute(
        """
        DELETE FROM job_sources s
        USING jsonb_populate_recordset(NULL::job_sources, %s) incoming
        WHERE s.source_fingerprint=incoming.source_fingerprint
           OR (s.source=incoming.source AND s.source_job_id=incoming.source_job_id)
        """,
        (Jsonb(sources),),
    )
    await db.execute("DELETE FROM job_sources WHERE job_id=%s", (job_id,))
    await db.execute(_INSERT_SOURCES, (job_id, Jsonb(sources)))


async def apply_package(db, rows, package, *, snapshot):
    version = package["version"]
    keys = [UUID(row["job_id"]) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate job identity in package")
    async with db.transaction():
        cursor = (
            await (await db.execute("SELECT version FROM public_job_sync FOR UPDATE")).fetchone()
        )[0]
        if cursor >= version:
            return 0
        if not snapshot and package["from_version"] != cursor:
            raise ValueError("Delta does not follow the committed cursor")
        deleted = []
        for row in rows:
            if row.get("deleted"):
                if snapshot:
                    raise ValueError("Unexpected tombstone in snapshot")
                deleted.append(UUID(row["job_id"]))
            else:
                await _upsert(db, row)
        # A removed job is deleted. Tracker entries keep their own copy of the posting
        # (job_id is set to NULL); recommendation documents cascade.
        if snapshot:
            await db.execute("DELETE FROM jobs WHERE job_id <> ALL(%s)", (keys,))
        elif deleted:
            await db.execute("DELETE FROM jobs WHERE job_id = ANY(%s)", (deleted,))
        await db.execute("UPDATE public_job_sync SET version=%s, synced_at=now()", (version,))
    return len(rows)


async def _download(client, base, package, cache, folder):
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

    def verify():
        try:
            return decode_package(path.read_bytes(), package)
        except Exception:
            path.unlink(missing_ok=True)
            raise

    return await asyncio.to_thread(verify), path


async def sync_feed(manifest_url, cache: Path):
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
        target = manifest["version"]
        snapshot = manifest["snapshot"]
        if manifest["format"] != 1 or snapshot["version"] != target or target < 1:
            raise ValueError("Unsupported or inconsistent public job manifest")
        async with await psycopg.AsyncConnection.connect(
            os.environ["DATABASE_URL"], autocommit=True
        ) as db:
            cursor = (await (await db.execute("SELECT version FROM public_job_sync")).fetchone())[0]
            applied = 0
            deltas = {p["from_version"]: p for p in manifest["deltas"]}
            while cursor < target:
                delta = deltas.get(cursor) if cursor else None
                if delta and cursor < delta["version"] <= target:
                    try:
                        rows, path = await _download(client, base, delta, cache, "deltas")
                    except httpx.HTTPStatusError as error:
                        if error.response.status_code not in (404, 410):
                            raise
                    except ValueError:
                        pass  # A corrupt delta can be repaired by the verified current snapshot.
                    else:
                        applied += await apply_package(db, rows, delta, snapshot=False)
                        cursor = delta["version"]
                        path.unlink(missing_ok=True)
                        continue
                rows, path = await _download(client, base, snapshot, cache, "snapshots")
                applied += await apply_package(db, rows, snapshot, snapshot=True)
                cursor = target
                path.unlink(missing_ok=True)
            await db.execute("UPDATE public_job_sync SET synced_at=now()")
    for stale in cache.glob("*.part"):
        stale.unlink(missing_ok=True)
    return {"status": "success", "version": cursor, "records_applied": applied}
