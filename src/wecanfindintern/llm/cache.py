"""Content-addressed SQLite cache for LLM responses.

Keys are SHA-256 over provider + model + system prompt + user prompt, so
identical inputs return the stored response without a provider call.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import UTC, datetime, timedelta

from wecanfindintern.db.helpers import format_dt, utc_now_iso
from wecanfindintern.db.sqlite import WRITE_PRIORITY_BACKGROUND, SqliteStore

DEFAULT_TTL_DAYS = 7

_cache_store: SqliteStore | None = None


def configure(store: SqliteStore | None) -> None:
    """Point the cache at the catalog SqliteStore; ``None`` disables caching."""

    global _cache_store
    _cache_store = store


def cache_enabled() -> bool:
    return _cache_store is not None


def _ttl_days() -> float:
    raw = os.getenv("LLM_CACHE_TTL", f"{DEFAULT_TTL_DAYS}").strip().lower()
    token = raw.split()[0] if raw else str(DEFAULT_TTL_DAYS)
    try:
        return max(0.0, float(token))
    except ValueError:
        return float(DEFAULT_TTL_DAYS)


def _cutoff_iso() -> str:
    return format_dt(datetime.now(UTC) - timedelta(days=_ttl_days())) or utc_now_iso()


def cache_key(provider: str, model: str, system_prompt: str, user_prompt: str) -> str:
    digest = hashlib.sha256()
    for part in (provider, model, system_prompt, user_prompt):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def lookup(key: str) -> str | None:
    """Return the cached response, or None on miss/disabled/expiry."""

    if _cache_store is None:
        return None
    cutoff = _cutoff_iso()
    try:
        row = _cache_store.read_sync(
            lambda conn: conn.execute(
                """SELECT response FROM llm_cache
                WHERE cache_key = ? AND created_at > ?;""",
                (key, cutoff),
            ).fetchone()
        )
        return row["response"] if row else None
    except (sqlite3.Error, RuntimeError):
        return None


def store(key: str, provider: str, model: str, response: str) -> None:
    if _cache_store is None:
        return
    now = utc_now_iso()
    try:
        _cache_store.write_sync(
            lambda conn: conn.execute(
                """INSERT INTO llm_cache (cache_key, provider, model, response, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (cache_key) DO UPDATE SET
                    response = excluded.response,
                    created_at = excluded.created_at;""",
                (key, provider, model, response, now),
            ),
            priority=WRITE_PRIORITY_BACKGROUND,
        )
    except (sqlite3.Error, RuntimeError):
        return


def purge_expired() -> int:
    if _cache_store is None:
        return 0
    cutoff = _cutoff_iso()
    try:
        return _cache_store.write_sync(
            lambda conn: (
                conn.execute(
                    "DELETE FROM llm_cache WHERE created_at < ?;",
                    (cutoff,),
                ).rowcount
                or 0
            ),
            priority=WRITE_PRIORITY_BACKGROUND,
        )
    except (sqlite3.Error, RuntimeError):
        return 0
