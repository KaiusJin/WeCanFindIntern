"""SQLite persistence for AI Agent sessions, messages, tool calls and approvals."""

from __future__ import annotations

import sqlite3
from typing import Any
from uuid import UUID

from wecanfindintern.agent.models import (
    AgentApproval,
    AgentMessage,
    AgentRole,
    AgentSession,
    AgentToolCall,
)
from wecanfindintern.db.helpers import dumps_json, loads_json, new_uuid, parse_dt, utc_now_iso
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore


def _session_from_row(row: dict[str, Any]) -> AgentSession:
    return AgentSession.model_validate(
        {
            "id": row["id"],
            "title": row["title"],
            "created_at": parse_dt(row["created_at"]),
            "updated_at": parse_dt(row["updated_at"]),
        }
    )


def _message_from_row(row: dict[str, Any]) -> AgentMessage:
    return AgentMessage.model_validate(
        {
            "id": row["id"],
            "session_id": row["session_id"],
            "role": row["role"],
            "content": row["content"],
            "created_at": parse_dt(row["created_at"]),
        }
    )


def _tool_call_from_row(row: dict[str, Any]) -> AgentToolCall:
    return AgentToolCall.model_validate(
        {
            "id": row["id"],
            "session_id": row["session_id"],
            "message_id": row["message_id"],
            "tool_name": row["tool_name"],
            "arguments": loads_json(row["arguments"], {}),
            "status": row["status"],
            "result": loads_json(row["result"], None),
            "error": row["error"],
            "created_at": parse_dt(row["created_at"]),
            "updated_at": parse_dt(row["updated_at"]),
        }
    )


def _approval_from_row(row: dict[str, Any]) -> AgentApproval:
    return AgentApproval.model_validate(
        {
            "id": row["id"],
            "session_id": row["session_id"],
            "tool_name": row["tool_name"],
            "arguments": loads_json(row["arguments"], {}),
            "preview": loads_json(row["preview"], {}),
            "status": row["status"],
            "created_at": parse_dt(row["created_at"]),
            "decided_at": parse_dt(row["decided_at"]),
        }
    )


class AgentRepository:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    async def create_session(self, *, title: str | None = None) -> AgentSession:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentSession:
            row = conn.execute(
                """INSERT INTO agent_sessions (public_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                RETURNING public_id AS id, title, created_at, updated_at;""",
                (new_uuid(), title or "New conversation", now, now),
            ).fetchone()
            return _session_from_row(row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_sessions(self, *, limit: int = 20) -> list[AgentSession]:
        def _read(conn: sqlite3.Connection) -> list[AgentSession]:
            rows = conn.execute(
                """SELECT public_id AS id, title, created_at, updated_at
                FROM agent_sessions ORDER BY updated_at DESC, id DESC LIMIT ?;""",
                (limit,),
            ).fetchall()
            return [_session_from_row(row) for row in rows]

        return await self.store.read(_read)

    async def list_sessions_with_meta(self, *, limit: int = 30) -> list[dict[str, Any]]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                """SELECT public_id AS id, title, created_at, updated_at, last_message_at
                FROM agent_sessions
                ORDER BY COALESCE(last_message_at, updated_at) DESC, id DESC
                LIMIT ?;""",
                (limit,),
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "created_at": parse_dt(row["created_at"]),
                    "updated_at": parse_dt(row["updated_at"]),
                    "last_message_at": parse_dt(row["last_message_at"]),
                }
                for row in rows
            ]

        return await self.store.read(_read)

    async def get_session(self, public_id: UUID) -> AgentSession | None:
        def _read(conn: sqlite3.Connection) -> AgentSession | None:
            row = conn.execute(
                """SELECT public_id AS id, title, created_at, updated_at
                FROM agent_sessions WHERE public_id = ?;""",
                (str(public_id),),
            ).fetchone()
            return _session_from_row(row) if row else None

        return await self.store.read(_read)

    async def update_session_title(
        self, public_id: UUID, title: str
    ) -> AgentSession | None:
        def _op(conn: sqlite3.Connection) -> AgentSession | None:
            row = conn.execute(
                """UPDATE agent_sessions SET title = ?, updated_at = ?
                WHERE public_id = ?
                RETURNING public_id AS id, title, created_at, updated_at;""",
                (title, utc_now_iso(), str(public_id)),
            ).fetchone()
            return _session_from_row(row) if row else None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def delete_session(self, public_id: UUID) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                "DELETE FROM agent_sessions WHERE public_id = ? RETURNING public_id;",
                (str(public_id),),
            ).fetchone()
            return row is not None

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def touch_session(self, public_id: UUID) -> None:
        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE agent_sessions SET updated_at = ? WHERE public_id = ?;",
                (utc_now_iso(), str(public_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def add_message(
        self,
        session_id: UUID,
        role: AgentRole,
        content: str,
        *,
        token_count: int = 0,
    ) -> AgentMessage:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentMessage:
            session = conn.execute(
                "SELECT id, public_id FROM agent_sessions WHERE public_id = ?;",
                (str(session_id),),
            ).fetchone()
            if session is None:
                raise ValueError(f"Agent session not found: {session_id}")
            row = conn.execute(
                """INSERT INTO agent_messages (
                    public_id, session_id, role, content, created_at, token_count
                )
                VALUES (?, ?, ?, ?, ?, ?)
                RETURNING public_id AS id, role, content, created_at;""",
                (new_uuid(), session["id"], role, content, now, token_count),
            ).fetchone()
            return _message_from_row({**row, "session_id": session["public_id"]})

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_messages(
        self, session_id: UUID, *, limit: int = 60
    ) -> list[AgentMessage]:
        def _read(conn: sqlite3.Connection) -> list[AgentMessage]:
            rows = conn.execute(
                """SELECT id, session_id, role, content, created_at
                FROM (
                    SELECT m.public_id AS id, s.public_id AS session_id,
                        m.role, m.content, m.created_at, m.id AS internal_id
                    FROM agent_messages m
                    JOIN agent_sessions s ON s.id = m.session_id
                    WHERE s.public_id = ?
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT ?
                ) AS recent_messages
                ORDER BY created_at ASC, internal_id ASC;""",
                (str(session_id), limit),
            ).fetchall()
            return [_message_from_row(row) for row in rows]

        return await self.store.read(_read)

    async def add_tool_call(
        self,
        *,
        session_id: UUID,
        message_id: UUID | None,
        tool_name: str,
        arguments: dict[str, Any],
        status: str = "succeeded",
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> AgentToolCall:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentToolCall:
            session = conn.execute(
                "SELECT id, public_id FROM agent_sessions WHERE public_id = ?;",
                (str(session_id),),
            ).fetchone()
            if session is None:
                raise ValueError(f"Agent session not found: {session_id}")
            msg_internal_id = None
            msg_public_id = None
            if message_id is not None:
                msg = conn.execute(
                    "SELECT id, public_id FROM agent_messages "
                    "WHERE public_id = ? AND session_id = ?;",
                    (str(message_id), session["id"]),
                ).fetchone()
                if msg is not None:
                    msg_internal_id = msg["id"]
                    msg_public_id = msg["public_id"]
            row = conn.execute(
                """INSERT INTO agent_tool_calls (
                    public_id, session_id, message_id, tool_name, arguments,
                    status, result, error, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING public_id AS id, tool_name, arguments, status,
                          result, error, created_at, updated_at;""",
                (
                    new_uuid(),
                    session["id"],
                    msg_internal_id,
                    tool_name,
                    dumps_json(arguments),
                    status,
                    dumps_json(result) if result is not None else None,
                    error,
                    now,
                    now,
                ),
            ).fetchone()
            return _tool_call_from_row(
                {**row, "session_id": session["public_id"], "message_id": msg_public_id}
            )

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_tool_calls(
        self, session_id: UUID, *, limit: int = 100
    ) -> list[AgentToolCall]:
        def _read(conn: sqlite3.Connection) -> list[AgentToolCall]:
            rows = conn.execute(
                """SELECT id, session_id, message_id, tool_name, arguments,
                    status, result, error, created_at, updated_at
                FROM (
                    SELECT t.public_id AS id, s.public_id AS session_id,
                        m.public_id AS message_id, t.tool_name,
                        t.arguments, t.status, t.result, t.error,
                        t.created_at, t.updated_at, t.id AS internal_id
                    FROM agent_tool_calls t
                    JOIN agent_sessions s ON s.id = t.session_id
                    LEFT JOIN agent_messages m ON m.id = t.message_id
                    WHERE s.public_id = ?
                    ORDER BY t.created_at DESC, t.id DESC
                    LIMIT ?
                ) AS recent_tool_calls
                ORDER BY created_at ASC, internal_id ASC;""",
                (str(session_id), limit),
            ).fetchall()
            return [_tool_call_from_row(row) for row in rows]

        return await self.store.read(_read)

    async def create_approval(
        self,
        *,
        session_id: UUID,
        tool_name: str,
        arguments: dict[str, Any],
        preview: dict[str, Any],
    ) -> AgentApproval:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentApproval:
            session = conn.execute(
                "SELECT id, public_id FROM agent_sessions WHERE public_id = ?;",
                (str(session_id),),
            ).fetchone()
            if session is None:
                raise ValueError(f"Agent session not found: {session_id}")
            row = conn.execute(
                """INSERT INTO agent_approvals (
                    public_id, session_id, tool_name, arguments, preview, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                RETURNING public_id AS id, tool_name, arguments, preview,
                          status, created_at, decided_at;""",
                (
                    new_uuid(),
                    session["id"],
                    tool_name,
                    dumps_json(arguments),
                    dumps_json(preview),
                    now,
                ),
            ).fetchone()
            return _approval_from_row({**row, "session_id": session["public_id"]})

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_pending_approvals(self, session_id: UUID) -> list[AgentApproval]:
        def _read(conn: sqlite3.Connection) -> list[AgentApproval]:
            rows = conn.execute(
                """SELECT a.public_id AS id, s.public_id AS session_id, a.tool_name,
                    a.arguments, a.preview, a.status, a.created_at, a.decided_at
                FROM agent_approvals a
                JOIN agent_sessions s ON s.id = a.session_id
                WHERE s.public_id = ? AND a.status = 'pending'
                ORDER BY a.created_at ASC, a.id ASC;""",
                (str(session_id),),
            ).fetchall()
            return [_approval_from_row(row) for row in rows]

        return await self.store.read(_read)

    async def get_approval(self, public_id: UUID) -> AgentApproval | None:
        def _read(conn: sqlite3.Connection) -> AgentApproval | None:
            row = conn.execute(
                """SELECT a.public_id AS id, s.public_id AS session_id, a.tool_name,
                    a.arguments, a.preview, a.status, a.created_at, a.decided_at
                FROM agent_approvals a
                JOIN agent_sessions s ON s.id = a.session_id
                WHERE a.public_id = ?;""",
                (str(public_id),),
            ).fetchone()
            return _approval_from_row(row) if row else None

        return await self.store.read(_read)

    async def decide_approval(
        self, public_id: UUID, status: str
    ) -> AgentApproval | None:
        if status not in {"approved", "denied"}:
            raise ValueError(f"Invalid approval status: {status}")

        def _op(conn: sqlite3.Connection) -> AgentApproval | None:
            row = conn.execute(
                """UPDATE agent_approvals SET status = ?, decided_at = ?
                WHERE public_id = ? AND status = 'pending'
                RETURNING public_id AS id, session_id, tool_name, arguments, preview,
                          status, created_at, decided_at;""",
                (status, utc_now_iso(), str(public_id)),
            ).fetchone()
            if row is None:
                return None
            session = conn.execute(
                "SELECT public_id FROM agent_sessions WHERE id = ?;", (row["session_id"],)
            ).fetchone()
            return _approval_from_row({**row, "session_id": session["public_id"]})

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def append_audit(
        self,
        *,
        session_id: UUID | None = None,
        user_intent: str | None = None,
        tool_name: str | None = None,
        arguments_summary: str | None = None,
        approval_status: str | None = None,
        result_summary: str | None = None,
        error: str | None = None,
    ) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            if session_id is None:
                conn.execute(
                    """INSERT INTO agent_audit_log (
                        session_id, user_intent, tool_name, arguments_summary,
                        approval_status, result_summary, error, created_at
                    ) VALUES (NULL, ?, ?, ?, ?, ?, ?, ?);""",
                    (
                        user_intent,
                        tool_name,
                        arguments_summary,
                        approval_status,
                        result_summary,
                        error,
                        now,
                    ),
                )
                return
            conn.execute(
                """INSERT INTO agent_audit_log (
                    session_id, user_intent, tool_name, arguments_summary,
                    approval_status, result_summary, error, created_at
                )
                SELECT id, ?, ?, ?, ?, ?, ?, ?
                FROM agent_sessions WHERE public_id = ?;""",
                (
                    user_intent,
                    tool_name,
                    arguments_summary,
                    approval_status,
                    result_summary,
                    error,
                    now,
                    str(session_id),
                ),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)
