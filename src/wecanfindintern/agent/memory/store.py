"""SQLite persistence for agent conversation memory (window and rolling summary)."""

from __future__ import annotations

import sqlite3
from uuid import UUID

from wecanfindintern.agent.memory.models import (
    ConversationSummary,
    MemoryMessage,
    SessionMemoryState,
)
from wecanfindintern.db.helpers import (
    dumps_json,
    loads_json,
    parse_dt,
    parse_uuid,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore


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
