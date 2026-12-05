"""SQLite persistence for agent memory (summaries, long-term memories, preferences)."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from hashlib import sha256
from uuid import UUID

from wecanfindintern.agent.memory.models import (
    MEMORY_STATUS_ACTIVE,
    MEMORY_STATUS_EXPIRED,
    MEMORY_STATUS_SUPERSEDED,
    ConversationSummary,
    MemoryMessage,
    MemoryRecord,
    SessionMemoryState,
)
from wecanfindintern.db.helpers import (
    dumps_json,
    format_dt,
    in_clause,
    loads_json,
    new_uuid,
    parse_dt,
    parse_uuid,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore


def memory_content_hash(content: str) -> str:
    normalized = " ".join(content.strip().lower().split())
    return sha256(normalized.encode("utf-8")).hexdigest()


class AgentMemoryStore:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    # ------------------------------------------------------------------
    # Session state
    # ------------------------------------------------------------------

    async def load_session_state(self, session_id: UUID) -> SessionMemoryState:
        def _read(conn: sqlite3.Connection) -> dict | None:
            return conn.execute(
                """SELECT public_id AS session_id, summary_text, summary_json,
                    summary_version, summary_token_count,
                    summary_covers_through_message_id,
                    extraction_covers_through_message_id
                FROM agent_sessions WHERE public_id = ?;""",
                (str(session_id),),
            ).fetchone()

        row = await self.store.read(_read)
        if row is None:
            raise ValueError(f"Agent session not found: {session_id}")
        return SessionMemoryState(
            session_id=parse_uuid(row["session_id"]),
            summary_text=row["summary_text"],
            summary_json=loads_json(row["summary_json"], None),
            summary_version=row["summary_version"] or 0,
            summary_token_count=row["summary_token_count"] or 0,
            summary_covers_through_message_id=parse_uuid(
                row["summary_covers_through_message_id"]
            ),
            extraction_covers_through_message_id=parse_uuid(
                row["extraction_covers_through_message_id"]
            ),
        )

    async def touch_last_message(self, session_id: UUID) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE agent_sessions SET last_message_at = ?, updated_at = ? "
                "WHERE public_id = ?;",
                (now, now, str(session_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    async def load_messages_after(
        self,
        session_id: UUID,
        after_message_id: UUID | None,
        limit: int,
    ) -> list[MemoryMessage]:
        def _read(conn: sqlite3.Connection) -> list[dict]:
            if after_message_id is None:
                return conn.execute(
                    """SELECT m.public_id AS id, s.public_id AS session_id, m.role, m.content,
                        m.token_count, m.created_at
                    FROM agent_messages m
                    JOIN agent_sessions s ON s.id = m.session_id
                    WHERE s.public_id = ?
                    ORDER BY m.created_at, m.id
                    LIMIT ?;""",
                    (str(session_id), limit),
                ).fetchall()
            anchor = conn.execute(
                "SELECT created_at, id FROM agent_messages WHERE public_id = ?;",
                (str(after_message_id),),
            ).fetchone()
            if anchor is None:
                return []
            return conn.execute(
                """SELECT m.public_id AS id, s.public_id AS session_id, m.role, m.content,
                    m.token_count, m.created_at
                FROM agent_messages m
                JOIN agent_sessions s ON s.id = m.session_id
                WHERE s.public_id = ?
                  AND (m.created_at > ? OR (m.created_at = ? AND m.id > ?))
                ORDER BY m.created_at, m.id
                LIMIT ?;""",
                (str(session_id), anchor["created_at"], anchor["created_at"], anchor["id"], limit),
            ).fetchall()

        rows = await self.store.read(_read)
        return [
            MemoryMessage(
                id=parse_uuid(row["id"]),
                session_id=parse_uuid(row["session_id"]),
                role=row["role"],
                content=row["content"],
                token_count=row["token_count"] or 0,
                created_at=parse_dt(row["created_at"]),
            )
            for row in rows
        ]

    async def unsummarized_token_count(
        self, session_id: UUID, after_message_id: UUID | None
    ) -> int:
        def _read(conn: sqlite3.Connection) -> int:
            if after_message_id is None:
                row = conn.execute(
                    """SELECT COALESCE(SUM(m.token_count), 0) AS total
                    FROM agent_messages m
                    JOIN agent_sessions s ON s.id = m.session_id
                    WHERE s.public_id = ?;""",
                    (str(session_id),),
                ).fetchone()
                return int(row["total"] or 0) if row else 0
            anchor = conn.execute(
                "SELECT created_at, id FROM agent_messages WHERE public_id = ?;",
                (str(after_message_id),),
            ).fetchone()
            if anchor is None:
                return 0
            row = conn.execute(
                """SELECT COALESCE(SUM(m.token_count), 0) AS total
                FROM agent_messages m
                JOIN agent_sessions s ON s.id = m.session_id
                WHERE s.public_id = ?
                  AND (m.created_at > ? OR (m.created_at = ? AND m.id > ?));""",
                (str(session_id), anchor["created_at"], anchor["created_at"], anchor["id"]),
            ).fetchone()
            return int(row["total"] or 0) if row else 0

        return await self.store.read(_read)

    # ------------------------------------------------------------------
    # Rolling summaries
    # ------------------------------------------------------------------

    async def save_summary(
        self, summary: ConversationSummary, expected_version: int
    ) -> bool:
        now = utc_now_iso()
        summary_json = dumps_json(summary.summary_json)
        covers_id = (
            str(summary.covers_through_message_id)
            if summary.covers_through_message_id is not None
            else None
        )

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                """UPDATE agent_sessions
                SET summary_text = ?, summary_json = ?, summary_version = ?,
                    summary_token_count = ?,
                    summary_covers_through_message_id = ?, updated_at = ?
                WHERE public_id = ? AND summary_version = ?;""",
                (
                    summary.summary_text,
                    summary_json,
                    summary.version,
                    summary.token_count,
                    covers_id,
                    now,
                    str(summary.session_id),
                    expected_version,
                ),
            )
            if (cur.rowcount or 0) != 1:
                return False
            conn.execute(
                """INSERT INTO agent_conversation_summaries (
                    session_id, version, summary_text, summary_json, token_count,
                    covered_message_count, covers_through_message_id, provider, model, created_at
                )
                SELECT id, ?, ?, ?, ?, ?, ?, ?, ?, ?
                FROM agent_sessions WHERE public_id = ?
                ON CONFLICT (session_id, version) DO NOTHING;""",
                (
                    summary.version,
                    summary.summary_text,
                    summary_json,
                    summary.token_count,
                    summary.covered_message_count,
                    covers_id,
                    summary.provider,
                    summary.model,
                    now,
                    str(summary.session_id),
                ),
            )
            return True

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def advance_extraction_watermark(
        self, session_id: UUID, through_message_id: UUID
    ) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """UPDATE agent_sessions
                SET extraction_covers_through_message_id = ?, updated_at = ?
                WHERE public_id = ?;""",
                (str(through_message_id), now, str(session_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    # ------------------------------------------------------------------
    # Long-term memories
    # ------------------------------------------------------------------

    async def insert_memory(
        self,
        *,
        session_id: UUID | None,
        memory_type: str,
        content: str,
        confidence: float,
        source_message_id: UUID | None,
        expires_at: datetime | None,
    ) -> UUID | None:
        """Insert one memory; returns None when an identical active one exists."""

        content_hash = memory_content_hash(content)
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> UUID | None:
            internal_session_id = None
            if session_id is not None:
                srow = conn.execute(
                    "SELECT id FROM agent_sessions WHERE public_id = ?;",
                    (str(session_id),),
                ).fetchone()
                if srow is None:
                    return None
                internal_session_id = srow["id"]
            row = conn.execute(
                """INSERT INTO agent_memories (
                    public_id, session_id, memory_type, content, content_hash,
                    confidence, source_message_id, expires_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (content_hash) WHERE status = 'ACTIVE' DO NOTHING
                RETURNING public_id;""",
                (
                    new_uuid(),
                    internal_session_id,
                    memory_type,
                    content,
                    content_hash,
                    float(confidence),
                    str(source_message_id) if source_message_id is not None else None,
                    format_dt(expires_at),
                    now,
                    now,
                ),
            ).fetchone()
            return parse_uuid(row["public_id"]) if row else None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def supersede_memory(
        self, old_memory_id: UUID, new_memory_id: UUID
    ) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """UPDATE agent_memories
                SET status = ?, superseded_by = ?, updated_at = ?
                WHERE public_id = ? AND status = ?;""",
                (
                    MEMORY_STATUS_SUPERSEDED,
                    str(new_memory_id),
                    now,
                    str(old_memory_id),
                    MEMORY_STATUS_ACTIVE,
                ),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def load_active_memories(self, limit: int) -> list[MemoryRecord]:
        now = utc_now_iso()

        def _read(conn: sqlite3.Connection) -> list[dict]:
            return conn.execute(
                """SELECT m.public_id AS id, s.public_id AS session_id,
                    m.memory_type, m.content,
                    m.content_hash, m.confidence, m.status,
                    m.source_message_id, m.access_count, m.last_accessed_at, m.expires_at,
                    m.created_at, m.updated_at
                FROM agent_memories m
                LEFT JOIN agent_sessions s ON s.id = m.session_id
                WHERE m.status = ? AND (m.expires_at IS NULL OR m.expires_at > ?)
                ORDER BY m.updated_at DESC
                LIMIT ?;""",
                (MEMORY_STATUS_ACTIVE, now, limit),
            ).fetchall()

        rows = await self.store.read(_read)
        return [
            MemoryRecord(
                id=parse_uuid(row["id"]),
                session_id=parse_uuid(row["session_id"]),
                memory_type=row["memory_type"],
                content=row["content"],
                content_hash=row["content_hash"],
                confidence=float(row["confidence"]),
                status=row["status"],
                source_message_id=parse_uuid(row["source_message_id"]),
                access_count=row["access_count"] or 0,
                last_accessed_at=parse_dt(row["last_accessed_at"]),
                expires_at=parse_dt(row["expires_at"]),
                created_at=parse_dt(row["created_at"]),
                updated_at=parse_dt(row["updated_at"]),
            )
            for row in rows
        ]

    async def touch_memory_access(self, memory_ids: list[UUID]) -> None:
        if not memory_ids:
            return
        now = utc_now_iso()
        clause, params = in_clause([str(mid) for mid in memory_ids])

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                f"""UPDATE agent_memories
                SET access_count = access_count + 1, last_accessed_at = ?
                WHERE public_id IN {clause};""",
                [now, *params],
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def count_active_memories(self) -> int:
        def _read(conn: sqlite3.Connection) -> int:
            row = conn.execute(
                "SELECT count(*) AS total FROM agent_memories WHERE status = ?;",
                (MEMORY_STATUS_ACTIVE,),
            ).fetchone()
            return int(row["total"]) if row else 0

        return await self.store.read(_read)

    async def expire_lowest_value_memories(self, excess: int) -> int:
        if excess <= 0:
            return 0
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> int:
            cur = conn.execute(
                """UPDATE agent_memories
                SET status = ?, updated_at = ?
                WHERE public_id IN (
                    SELECT public_id FROM agent_memories
                    WHERE status = ?
                    ORDER BY confidence ASC,
                        COALESCE(last_accessed_at, created_at) ASC
                    LIMIT ?
                );""",
                (MEMORY_STATUS_EXPIRED, now, MEMORY_STATUS_ACTIVE, excess),
            )
            return cur.rowcount or 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def delete_memory(self, memory_id: UUID) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM agent_memories WHERE public_id = ?;",
                (str(memory_id),),
            )
            return (cur.rowcount or 0) > 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    # ------------------------------------------------------------------
    # Explicit preferences
    # ------------------------------------------------------------------

    async def load_user_preferences(self) -> dict[str, str]:
        def _read(conn: sqlite3.Connection) -> dict[str, str]:
            rows = conn.execute(
                "SELECT preference_key, preference_value FROM agent_user_preferences;"
            ).fetchall()
            return {row["preference_key"]: row["preference_value"] for row in rows}

        return await self.store.read(_read)

    async def upsert_user_preference(self, key: str, value: str) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """INSERT INTO agent_user_preferences (preference_key, preference_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (preference_key)
                DO UPDATE SET preference_value = excluded.preference_value,
                    updated_at = excluded.updated_at;""",
                (key, value, now),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def delete_user_preference(self, key: str) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM agent_user_preferences WHERE preference_key = ?;",
                (key,),
            )
            return (cur.rowcount or 0) > 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)
