"""SQLite persistence for Agent sessions, messages, turns, turn events and workflows."""

from __future__ import annotations

import sqlite3
from typing import Any
from uuid import UUID

from wecanfindintern.agent.models import (
    AgentMessage,
    AgentRole,
    AgentSession,
    AgentTurn,
    AgentWorkflow,
    TurnKind,
    TurnStatus,
    WorkflowStatus,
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
            "turn_id": row.get("turn_id"),
            "cards": loads_json(row.get("cards"), []),
            "created_at": parse_dt(row["created_at"]),
        }
    )


def _turn_from_row(row: dict[str, Any]) -> AgentTurn:
    return AgentTurn.model_validate(
        {
            "id": row["id"],
            "session_id": row["session_id"],
            "kind": row["kind"],
            "status": row["status"],
            "error": row["error"],
            "created_at": parse_dt(row["created_at"]),
            "finished_at": parse_dt(row["finished_at"]),
        }
    )


def _workflow_from_row(row: dict[str, Any]) -> AgentWorkflow:
    return AgentWorkflow.model_validate(
        {
            "id": row["id"],
            "session_id": row["session_id"],
            "name": row["name"],
            "title": row["title"],
            "status": row["status"],
            "waiting": loads_json(row["waiting"], None),
            "result": loads_json(row["result"], None),
            "error": row["error"],
            "created_at": parse_dt(row["created_at"]),
            "updated_at": parse_dt(row["updated_at"]),
        }
    )


_TURN_COLUMNS = """t.public_id AS id, s.public_id AS session_id, t.kind, t.status, t.error,
    t.created_at, t.finished_at"""
_WORKFLOW_COLUMNS = """w.public_id AS id, s.public_id AS session_id, w.name, w.title, w.status,
    w.waiting, w.result, w.error, w.created_at, w.updated_at"""


def _session_internal_id(conn: sqlite3.Connection, session_id: UUID) -> int:
    row = conn.execute(
        "SELECT id FROM agent_sessions WHERE public_id = ?;", (str(session_id),)
    ).fetchone()
    if row is None:
        raise ValueError(f"Agent session not found: {session_id}")
    return int(row["id"])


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
        turn_id: UUID | None = None,
        cards: list[dict[str, Any]] | None = None,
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
                    public_id, session_id, role, content, turn_id, cards, created_at, token_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING public_id AS id, role, content, turn_id, cards, created_at;""",
                (
                    new_uuid(),
                    session["id"],
                    role,
                    content,
                    str(turn_id) if turn_id else None,
                    dumps_json(cards or []),
                    now,
                    token_count,
                ),
            ).fetchone()
            return _message_from_row({**row, "session_id": session["public_id"]})

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_messages(
        self, session_id: UUID, *, limit: int = 60
    ) -> list[AgentMessage]:
        def _read(conn: sqlite3.Connection) -> list[AgentMessage]:
            rows = conn.execute(
                """SELECT id, session_id, role, content, turn_id, cards, created_at
                FROM (
                    SELECT m.public_id AS id, s.public_id AS session_id,
                        m.role, m.content, m.turn_id, m.cards, m.created_at,
                        m.id AS internal_id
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

    # -- turns ---------------------------------------------------------------

    async def create_turn(self, session_id: UUID, kind: TurnKind) -> AgentTurn:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentTurn:
            internal = _session_internal_id(conn, session_id)
            public_id = new_uuid()
            conn.execute(
                """INSERT INTO agent_turns (public_id, session_id, kind, status, created_at)
                VALUES (?, ?, ?, 'running', ?);""",
                (public_id, internal, kind, now),
            )
            row = conn.execute(
                f"""SELECT {_TURN_COLUMNS} FROM agent_turns t
                JOIN agent_sessions s ON s.id = t.session_id WHERE t.public_id = ?;""",
                (public_id,),
            ).fetchone()
            return _turn_from_row(row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def finish_turn(
        self, turn_id: UUID, status: TurnStatus, *, error: str | None = None
    ) -> None:
        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """UPDATE agent_turns SET status = ?, error = ?, finished_at = ?
                WHERE public_id = ?;""",
                (status, error, utc_now_iso(), str(turn_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def get_turn(self, turn_id: UUID) -> AgentTurn | None:
        def _read(conn: sqlite3.Connection) -> AgentTurn | None:
            row = conn.execute(
                f"""SELECT {_TURN_COLUMNS} FROM agent_turns t
                JOIN agent_sessions s ON s.id = t.session_id WHERE t.public_id = ?;""",
                (str(turn_id),),
            ).fetchone()
            return _turn_from_row(row) if row else None

        return await self.store.read(_read)

    async def running_turn(self, session_id: UUID) -> AgentTurn | None:
        def _read(conn: sqlite3.Connection) -> AgentTurn | None:
            row = conn.execute(
                f"""SELECT {_TURN_COLUMNS} FROM agent_turns t
                JOIN agent_sessions s ON s.id = t.session_id
                WHERE s.public_id = ? AND t.status = 'running'
                ORDER BY t.id DESC LIMIT 1;""",
                (str(session_id),),
            ).fetchone()
            return _turn_from_row(row) if row else None

        return await self.store.read(_read)

    async def fail_running_turns(self, error: str) -> int:
        """Mark turns left running by a previous process as failed."""

        def _op(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                """UPDATE agent_turns SET status = 'failed', error = ?, finished_at = ?
                WHERE status = 'running';""",
                (error, utc_now_iso()),
            )
            return cursor.rowcount

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def append_turn_event(
        self, turn_id: UUID, seq: int, event_type: str, payload: dict[str, Any]
    ) -> None:
        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """INSERT INTO agent_turn_events (turn_id, seq, type, payload, created_at)
                SELECT id, ?, ?, ?, ? FROM agent_turns WHERE public_id = ?;""",
                (seq, event_type, dumps_json(payload), utc_now_iso(), str(turn_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def list_turn_events(
        self, turn_id: UUID, *, after: int = 0
    ) -> list[dict[str, Any]]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                """SELECT e.seq, e.type, e.payload FROM agent_turn_events e
                JOIN agent_turns t ON t.id = e.turn_id
                WHERE t.public_id = ? AND e.seq > ? ORDER BY e.seq;""",
                (str(turn_id), after),
            ).fetchall()
            return [
                {"seq": row["seq"], "type": row["type"], **loads_json(row["payload"], {})}
                for row in rows
            ]

        return await self.store.read(_read)

    # -- workflows -----------------------------------------------------------

    async def create_workflow(
        self, session_id: UUID, name: str, *, title: str = ""
    ) -> AgentWorkflow:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> AgentWorkflow:
            internal = _session_internal_id(conn, session_id)
            public_id = new_uuid()
            conn.execute(
                """INSERT INTO agent_workflows (
                    public_id, session_id, name, title, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'running', ?, ?);""",
                (public_id, internal, name, title, now, now),
            )
            row = conn.execute(
                f"""SELECT {_WORKFLOW_COLUMNS} FROM agent_workflows w
                JOIN agent_sessions s ON s.id = w.session_id WHERE w.public_id = ?;""",
                (public_id,),
            ).fetchone()
            return _workflow_from_row(row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def update_workflow(
        self,
        workflow_id: UUID,
        *,
        status: WorkflowStatus,
        waiting: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        title: str | None = None,
    ) -> None:
        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """UPDATE agent_workflows
                SET status = ?, waiting = ?, result = COALESCE(?, result), error = ?,
                    title = COALESCE(?, title), updated_at = ?
                WHERE public_id = ?;""",
                (
                    status,
                    dumps_json(waiting) if waiting is not None else None,
                    dumps_json(result) if result is not None else None,
                    error,
                    title,
                    utc_now_iso(),
                    str(workflow_id),
                ),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def get_workflow(self, workflow_id: UUID) -> AgentWorkflow | None:
        def _read(conn: sqlite3.Connection) -> AgentWorkflow | None:
            row = conn.execute(
                f"""SELECT {_WORKFLOW_COLUMNS} FROM agent_workflows w
                JOIN agent_sessions s ON s.id = w.session_id WHERE w.public_id = ?;""",
                (str(workflow_id),),
            ).fetchone()
            return _workflow_from_row(row) if row else None

        return await self.store.read(_read)

    async def list_workflows(
        self, session_id: UUID, *, active_only: bool = False
    ) -> list[AgentWorkflow]:
        def _read(conn: sqlite3.Connection) -> list[AgentWorkflow]:
            where = "AND w.status IN ('running', 'waiting')" if active_only else ""
            rows = conn.execute(
                f"""SELECT {_WORKFLOW_COLUMNS} FROM agent_workflows w
                JOIN agent_sessions s ON s.id = w.session_id
                WHERE s.public_id = ? {where}
                ORDER BY w.updated_at DESC, w.id DESC LIMIT 50;""",
                (str(session_id),),
            ).fetchall()
            return [_workflow_from_row(row) for row in rows]

        return await self.store.read(_read)

    async def waiting_workflow(self, session_id: UUID) -> AgentWorkflow | None:
        """The most recent workflow in this session waiting for the user, if any."""

        def _read(conn: sqlite3.Connection) -> AgentWorkflow | None:
            row = conn.execute(
                f"""SELECT {_WORKFLOW_COLUMNS} FROM agent_workflows w
                JOIN agent_sessions s ON s.id = w.session_id
                WHERE s.public_id = ? AND w.status = 'waiting'
                ORDER BY w.updated_at DESC, w.id DESC LIMIT 1;""",
                (str(session_id),),
            ).fetchone()
            return _workflow_from_row(row) if row else None

        return await self.store.read(_read)

    async def list_session_workflow_ids(self, session_id: UUID) -> list[str]:
        def _read(conn: sqlite3.Connection) -> list[str]:
            rows = conn.execute(
                """SELECT w.public_id FROM agent_workflows w
                JOIN agent_sessions s ON s.id = w.session_id WHERE s.public_id = ?;""",
                (str(session_id),),
            ).fetchall()
            return [row["public_id"] for row in rows]

        return await self.store.read(_read)

    async def finished_workflow_ids(self, *, older_than_iso: str) -> list[str]:
        def _read(conn: sqlite3.Connection) -> list[str]:
            rows = conn.execute(
                """SELECT public_id FROM agent_workflows
                WHERE status IN ('completed', 'failed', 'cancelled') AND updated_at < ?;""",
                (older_than_iso,),
            ).fetchall()
            return [row["public_id"] for row in rows]

        return await self.store.read(_read)
