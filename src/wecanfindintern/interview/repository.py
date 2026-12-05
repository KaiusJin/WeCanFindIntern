"""SQLite persistence for mock-interview practice sessions and analyzed answers."""

from __future__ import annotations

import sqlite3
from typing import Any
from uuid import UUID

from wecanfindintern.db.helpers import (
    dumps_json,
    loads_json,
    new_uuid,
    parse_dt,
    parse_uuid,
    utc_now_iso,
)
from wecanfindintern.db.sqlite import WRITE_PRIORITY_USER, SqliteStore

SESSION_LIST_LIMIT = 30


def _decode_session(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": parse_uuid(row["id"]),
        "job_description": row["job_description"],
        "provider": row["provider"],
        "model_name": row["model_name"],
        "questions": loads_json(row["questions"], []),
        "created_at": parse_dt(row["created_at"]),
        "updated_at": parse_dt(row["updated_at"]),
    }


def _decode_answer(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": parse_uuid(row["id"]),
        "question_index": int(row["question_index"]),
        "question_text": row["question_text"],
        "answer_text": row["answer_text"],
        "transcript": row["transcript"],
        "transcript_language": row["transcript_language"],
        "duration_seconds": float(row["duration_seconds"]),
        "score": int(row["score"]),
        "summary": row["summary"],
        "star_feedback": row["star_feedback"],
        "criteria_results": loads_json(row["criteria_results"], []),
        "timeline": loads_json(row["timeline"], []),
        "advice": loads_json(row["advice"], []),
        "provider": row["provider"],
        "model_name": row["model_name"],
        "created_at": parse_dt(row["created_at"]),
    }


class InterviewRepository:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    async def create_session(
        self,
        *,
        job_description: str,
        provider: str,
        model_name: str,
        questions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        session_id = new_uuid()

        def _op(conn: sqlite3.Connection) -> dict[str, Any]:
            row = conn.execute(
                """INSERT INTO interview_sessions (
                    id, job_description, provider, model_name, questions, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                RETURNING id, job_description, provider, model_name, questions,
                          created_at, updated_at;""",
                (
                    session_id,
                    job_description,
                    provider,
                    model_name,
                    dumps_json(questions),
                    now,
                    now,
                ),
            ).fetchone()
            return _decode_session(row)

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def get_session(self, session_id: UUID) -> dict[str, Any] | None:
        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                """SELECT id, job_description, provider, model_name, questions,
                          created_at, updated_at
                FROM interview_sessions WHERE id = ?;""",
                (str(session_id),),
            ).fetchone()
            if row is None:
                return None
            answers = conn.execute(
                """SELECT id, question_index, question_text, answer_text, transcript,
                          transcript_language, duration_seconds, score, summary,
                          star_feedback, criteria_results, timeline, advice,
                          provider, model_name, created_at
                FROM interview_answers
                WHERE session_id = ?
                ORDER BY question_index;""",
                (str(session_id),),
            ).fetchall()
            session = _decode_session(row)
            session["answers"] = [_decode_answer(item) for item in answers]
            return session

        return await self.store.read(_read)

    async def list_sessions(self, *, limit: int = SESSION_LIST_LIMIT) -> list[dict[str, Any]]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                """SELECT s.id, s.provider, s.model_name, s.created_at,
                          coalesce(json_array_length(s.questions), 0) AS question_count,
                          count(a.id) AS answer_count,
                          CAST(coalesce(round(avg(a.score)), 0) AS INTEGER) AS avg_score,
                          max(a.updated_at) AS last_practiced_at
                FROM interview_sessions s
                LEFT JOIN interview_answers a ON a.session_id = s.id
                GROUP BY s.id
                ORDER BY s.created_at DESC
                LIMIT ?;""",
                (limit,),
            ).fetchall()
            return [
                {
                    "id": parse_uuid(row["id"]),
                    "provider": row["provider"],
                    "model_name": row["model_name"],
                    "created_at": parse_dt(row["created_at"]),
                    "question_count": int(row["question_count"] or 0),
                    "answer_count": int(row["answer_count"] or 0),
                    "avg_score": int(row["avg_score"] or 0),
                    "last_practiced_at": parse_dt(row["last_practiced_at"]),
                }
                for row in rows
            ]

        return await self.store.read(_read)

    async def delete_session(self, session_id: UUID) -> bool:
        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM interview_sessions WHERE id = ?;", (str(session_id),)
            )
            return cur.rowcount > 0

        return await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def upsert_answer(
        self,
        *,
        session_id: UUID,
        question_index: int,
        question_text: str,
        answer_text: str,
        transcript: str,
        transcript_language: str,
        duration_seconds: float,
        score: int,
        summary: str,
        star_feedback: str,
        criteria_results: list[dict[str, Any]],
        timeline: list[dict[str, Any]],
        advice: list[str],
        provider: str,
        model_name: str,
    ) -> None:
        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """INSERT INTO interview_answers (
                    id, session_id, question_index, question_text, answer_text, transcript,
                    transcript_language, duration_seconds, score, summary, star_feedback,
                    criteria_results, timeline, advice, provider, model_name,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (session_id, question_index) DO UPDATE SET
                    question_text = excluded.question_text,
                    answer_text = excluded.answer_text,
                    transcript = excluded.transcript,
                    transcript_language = excluded.transcript_language,
                    duration_seconds = excluded.duration_seconds,
                    score = excluded.score,
                    summary = excluded.summary,
                    star_feedback = excluded.star_feedback,
                    criteria_results = excluded.criteria_results,
                    timeline = excluded.timeline,
                    advice = excluded.advice,
                    provider = excluded.provider,
                    model_name = excluded.model_name,
                    updated_at = excluded.updated_at;""",
                (
                    new_uuid(),
                    str(session_id),
                    question_index,
                    question_text,
                    answer_text,
                    transcript,
                    transcript_language,
                    duration_seconds,
                    score,
                    summary,
                    star_feedback,
                    dumps_json(criteria_results),
                    dumps_json(timeline),
                    dumps_json(advice),
                    provider,
                    model_name,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE interview_sessions SET updated_at = ? WHERE id = ?;",
                (now, str(session_id)),
            )

        await self.store.write(_op, priority=WRITE_PRIORITY_USER)

    async def validate_session_question(
        self, *, session_id: UUID, question_index: int, question_text: str
    ) -> None:
        """Validate the client reference against the immutable session question set."""

        if question_index < 0:
            raise ValueError("question_index must be non-negative")

        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                "SELECT questions FROM interview_sessions WHERE id = ?;",
                (str(session_id),),
            ).fetchone()

        row = await self.store.read(_read)
        if row is None:
            raise ValueError("Interview session not found")
        questions = loads_json(row["questions"], [])
        if question_index >= len(questions):
            raise ValueError("question_index is outside the session question set")
        stored_text = str(questions[question_index].get("question") or "").strip()
        if stored_text != question_text.strip():
            raise ValueError("question_context does not match the session question")

    async def practice_trend(self) -> dict[str, Any]:
        """Score trend across sessions for the progress panel."""

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                """SELECT s.id, s.created_at,
                          CAST(coalesce(round(avg(a.score)), 0) AS INTEGER) AS avg_score,
                          count(a.id) AS answer_count
                FROM interview_sessions s
                LEFT JOIN interview_answers a ON a.session_id = s.id
                GROUP BY s.id
                ORDER BY s.created_at;"""
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "created_at": parse_dt(row["created_at"]),
                    "avg_score": int(row["avg_score"] or 0),
                    "answer_count": int(row["answer_count"] or 0),
                }
                for row in rows
            ]

        rows = await self.store.read(_read)
        return summarize_trend(rows)


def summarize_trend(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure aggregation so the trend math is unit-testable."""

    scored = [row for row in rows if row["answer_count"] > 0]
    scores = [int(row["avg_score"]) for row in scored]
    first = scores[0] if scores else 0
    latest = scores[-1] if scores else 0
    return {
        "session_count": len(rows),
        "answered_sessions": len(scored),
        "answer_count": int(sum(int(row["answer_count"]) for row in rows)),
        "average_score": int(round(sum(scores) / len(scores))) if scores else 0,
        "first_session_score": first,
        "latest_session_score": latest,
        "improvement": latest - first,
        "trend": [
            {
                "session_id": str(row["id"]),
                "created_at": (
                    row["created_at"].isoformat()
                    if hasattr(row["created_at"], "isoformat")
                    else str(row["created_at"])
                ),
                "avg_score": int(row["avg_score"]),
                "answer_count": int(row["answer_count"]),
            }
            for row in rows
        ],
    }
