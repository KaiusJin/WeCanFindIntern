"""SQLite persistence for interaction events, explicit preferences, and overrides."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.feedback.models import (
    CareerPreferenceItem,
    FeedbackInsightsResponse,
    FeedbackOverride,
    InteractionEventRecord,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _loads_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


class FeedbackRepository:
    def __init__(self, store: SqliteStore) -> None:
        self._store = store

    async def record_events(self, rows: list[dict[str, Any]]) -> list[str]:
        if not rows:
            return []

        def _insert(conn: sqlite3.Connection) -> list[str]:
            ids: list[str] = []
            now = _utc_now_iso()
            for item in rows:
                event_id = item.get("id") or str(uuid4())
                occurred_at = item.get("occurred_at") or now
                if isinstance(occurred_at, datetime):
                    occurred_at = occurred_at.isoformat()
                conn.execute(
                    """
                    INSERT INTO interaction_events (
                        id, occurred_at, event_type, job_source, job_id, surface,
                        request_id, rank, dwell_ms, reason, reason_text, features, origin
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_id,
                        occurred_at,
                        item["event_type"],
                        item.get("job_source") or "public",
                        item["job_id"],
                        item["surface"],
                        item.get("request_id"),
                        item.get("rank"),
                        item.get("dwell_ms"),
                        item.get("reason"),
                        item.get("reason_text"),
                        json.dumps(item.get("features") or {}, ensure_ascii=False),
                        item.get("origin") or "user",
                    ),
                )
                ids.append(event_id)
            return ids

        return await self._store.write(_insert)

    async def list_events(
        self,
        *,
        limit: int = 200,
        event_types: list[str] | None = None,
    ) -> list[InteractionEventRecord]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            if event_types:
                placeholders = ",".join("?" for _ in event_types)
                sql = (
                    "SELECT * FROM interaction_events "
                    f"WHERE event_type IN ({placeholders}) "
                    "ORDER BY occurred_at DESC LIMIT ?"
                )
                params: list[Any] = [*event_types, limit]
            else:
                sql = "SELECT * FROM interaction_events ORDER BY occurred_at DESC LIMIT ?"
                params = [limit]
            return conn.execute(sql, params).fetchall()

        rows = await self._store.read(_query)
        return [
            InteractionEventRecord(
                id=row["id"],
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
                event_type=row["event_type"],
                job_source=row["job_source"],
                job_id=row["job_id"],
                surface=row["surface"],
                request_id=row["request_id"],
                rank=row["rank"],
                dwell_ms=row["dwell_ms"],
                reason=row["reason"],
                reason_text=row["reason_text"],
                features=_loads_json(row["features"], {}),
                origin=row["origin"],
            )
            for row in rows
        ]

    async def count_events(self) -> int:
        def _query(conn: sqlite3.Connection) -> int:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM interaction_events").fetchone()
            return int(row["cnt"]) if row else 0

        return await self._store.read(_query)

    async def record_recommendation_request(
        self,
        *,
        request_id: str | None = None,
        surface: str,
        scope: dict[str, Any] | None = None,
        ranker_version: str = "",
        model_version: int | None = None,
    ) -> str:
        rid = request_id or str(uuid4())
        now = _utc_now_iso()

        def _insert(conn: sqlite3.Connection) -> str:
            conn.execute(
                """
                INSERT INTO recommendation_requests (
                    id, surface, scope, ranker_version, model_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    surface,
                    json.dumps(scope or {}, ensure_ascii=False),
                    ranker_version,
                    model_version,
                    now,
                ),
            )
            return rid

        return await self._store.write(_insert)

    async def get_preferences(self) -> list[CareerPreferenceItem]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                "SELECT key, value, hard, updated_at FROM career_preferences ORDER BY key ASC"
            ).fetchall()

        rows = await self._store.read(_query)
        return [
            CareerPreferenceItem(
                key=row["key"],
                value=_loads_json(row["value"], None),
                hard=bool(row["hard"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    async def put_preferences(
        self, items: list[CareerPreferenceItem]
    ) -> list[CareerPreferenceItem]:
        now = _utc_now_iso()

        def _upsert(conn: sqlite3.Connection) -> None:
            for item in items:
                if item.value in (None, "", []):
                    conn.execute("DELETE FROM career_preferences WHERE key = ?", (item.key,))
                else:
                    conn.execute(
                        """
                        INSERT INTO career_preferences (key, value, hard, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET
                            value = excluded.value,
                            hard = excluded.hard,
                            updated_at = excluded.updated_at
                        """,
                        (
                            item.key,
                            json.dumps(item.value, ensure_ascii=False),
                            1 if item.hard else 0,
                            now,
                        ),
                    )

        await self._store.write(_upsert)
        return await self.get_preferences()

    async def list_overrides(self) -> list[FeedbackOverride]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                "SELECT feature, value, action, created_at FROM feedback_overrides "
                "ORDER BY feature ASC, value ASC"
            ).fetchall()

        rows = await self._store.read(_query)
        return [
            FeedbackOverride(
                feature=row["feature"],
                value=row["value"],
                action=row["action"],
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    async def upsert_override(
        self, feature: str, value: str, action: str
    ) -> list[FeedbackOverride]:
        now = _utc_now_iso()
        feat = feature.strip().lower()
        val = value.strip().lower()

        def _upsert(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO feedback_overrides (feature, value, action, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(feature, value) DO UPDATE SET
                    action = excluded.action,
                    created_at = excluded.created_at
                """,
                (feat, val, action, now),
            )

        await self._store.write(_upsert)
        return await self.list_overrides()

    async def delete_override(self, feature: str, value: str) -> bool:
        feat = feature.strip().lower()
        val = value.strip().lower()

        def _delete(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM feedback_overrides WHERE feature = ? AND value = ?",
                (feat, val),
            )
            return cur.rowcount > 0

        return await self._store.write(_delete)

    async def get_insights(self) -> FeedbackInsightsResponse:
        def _latest(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                "SELECT version, computed_at, event_count, affinities, competitiveness "
                "FROM feedback_models ORDER BY version DESC LIMIT 1"
            ).fetchone()

        row = await self._store.read(_latest)
        overrides = await self.list_overrides()
        if row is None:
            return FeedbackInsightsResponse(
                event_count=await self.count_events(),
                overrides=overrides,
            )
        return FeedbackInsightsResponse(
            model_version=int(row["version"]),
            event_count=int(row["event_count"]),
            computed_at=datetime.fromisoformat(row["computed_at"]),
            affinities=_loads_json(row["affinities"], {}),
            competitiveness=_loads_json(row["competitiveness"], {}),
            overrides=overrides,
        )

    async def save_model(
        self,
        *,
        event_count: int,
        affinities: dict[str, dict[str, float]],
        competitiveness: dict[str, dict[str, float]],
        embedding_version: str = "",
        keep_versions: int = 5,
    ) -> int:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> int:
            cur = conn.execute(
                """
                INSERT INTO feedback_models (
                    computed_at, event_count, affinities, competitiveness, embedding_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    now,
                    event_count,
                    json.dumps(affinities, ensure_ascii=False),
                    json.dumps(competitiveness, ensure_ascii=False),
                    embedding_version,
                ),
            )
            version = int(cur.lastrowid or 1)
            conn.execute(
                "DELETE FROM feedback_models WHERE version NOT IN ("
                "SELECT version FROM feedback_models ORDER BY version DESC LIMIT ?)",
                (keep_versions,),
            )
            return version

        return await self._store.write(_write)
