"""SQLite persistence for Knowledge Wiki claims, pages, versions, skills, and chunks."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import numpy as np

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.knowledge.models import (
    KnowledgeClaim,
    KnowledgePage,
    KnowledgePageVersion,
    KnowledgeSkill,
    WikiSearchHit,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _pack_vec(vec: list[float] | None) -> bytes | None:
    if not vec:
        return None
    return np.asarray(vec, dtype=np.float32).tobytes()


def _unpack_vec(blob: bytes | None) -> np.ndarray | None:
    if not blob:
        return None
    return np.frombuffer(blob, dtype=np.float32)


def _claim_from_row(row: dict[str, Any]) -> KnowledgeClaim:
    return KnowledgeClaim(
        id=row["id"],
        kind=row["kind"],
        subject_key=row["subject_key"],
        statement=row["statement"],
        attributes=_loads(row["attributes"], {}),
        evidence=row["evidence"] or "",
        source_type=row["source_type"],
        source_ref=row["source_ref"],
        confidence=float(row["confidence"]),
        status=row["status"],
        superseded_by=row["superseded_by"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _page_from_row(row: dict[str, Any]) -> KnowledgePage:
    return KnowledgePage(
        id=row["id"],
        slug=row["slug"],
        kind=row["kind"],
        title=row["title"],
        body_md=row["body_md"],
        claim_ids=_loads(row["claim_ids"], []),
        version=int(row["version"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


class KnowledgeRepository:
    def __init__(self, store: SqliteStore) -> None:
        self._store = store

    # ------------------------------------------------------------------ claims

    async def list_claims(
        self, *, status: str | None = None, kind: str | None = None
    ) -> list[KnowledgeClaim]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            clauses: list[str] = []
            params: list[Any] = []
            if status:
                clauses.append("status = ?")
                params.append(status)
            if kind:
                clauses.append("kind = ?")
                params.append(kind)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            return conn.execute(
                f"SELECT * FROM knowledge_claims {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()

        return [_claim_from_row(row) for row in await self._store.read(_query)]

    async def get_claim(self, claim_id: str) -> KnowledgeClaim | None:
        def _query(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                "SELECT * FROM knowledge_claims WHERE id = ?", (claim_id,)
            ).fetchone()

        row = await self._store.read(_query)
        return _claim_from_row(row) if row else None

    async def save_claims(
        self,
        claims: list[KnowledgeClaim],
        superseded: list[tuple[str, str]] | None = None,
    ) -> None:
        if not claims and not superseded:
            return

        def _write(conn: sqlite3.Connection) -> None:
            now = _utc_now_iso()
            for claim in claims:
                conn.execute(
                    """
                    INSERT INTO knowledge_claims (
                        id, kind, subject_key, statement, attributes, evidence,
                        source_type, source_ref, confidence, status, superseded_by,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        statement = excluded.statement,
                        attributes = excluded.attributes,
                        evidence = excluded.evidence,
                        confidence = excluded.confidence,
                        status = excluded.status,
                        superseded_by = excluded.superseded_by,
                        updated_at = excluded.updated_at
                    """,
                    (
                        claim.id,
                        claim.kind,
                        claim.subject_key,
                        claim.statement,
                        json.dumps(claim.attributes, ensure_ascii=False),
                        claim.evidence,
                        claim.source_type,
                        claim.source_ref,
                        claim.confidence,
                        claim.status,
                        claim.superseded_by,
                        claim.created_at.isoformat(),
                        claim.updated_at.isoformat(),
                    ),
                )
            for old_id, new_id in superseded or []:
                conn.execute(
                    "UPDATE knowledge_claims SET status = 'superseded', superseded_by = ?, "
                    "updated_at = ? WHERE id = ?",
                    (new_id, now, old_id),
                )

        await self._store.write(_write)

    async def decide_claim(
        self,
        claim_id: str,
        *,
        status: str,
        statement: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> KnowledgeClaim | None:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT * FROM knowledge_claims WHERE id = ?", (claim_id,)
            ).fetchone()
            if row is None:
                return None
            new_stmt = statement if statement is not None else row["statement"]
            new_attrs = (
                json.dumps(attributes, ensure_ascii=False)
                if attributes is not None
                else row["attributes"]
            )
            conn.execute(
                "UPDATE knowledge_claims SET status = ?, statement = ?, attributes = ?, "
                "updated_at = ? WHERE id = ?",
                (status, new_stmt, new_attrs, now, claim_id),
            )
            if status == "active":
                # An accepted claim replaces the older active fact about the same subject.
                conn.execute(
                    "UPDATE knowledge_claims SET status = 'superseded', superseded_by = ?, "
                    "updated_at = ? WHERE kind = ? AND subject_key = ? AND status = 'active' "
                    "AND id != ?",
                    (claim_id, now, row["kind"], row["subject_key"], claim_id),
                )
            return conn.execute(
                "SELECT * FROM knowledge_claims WHERE id = ?", (claim_id,)
            ).fetchone()

        updated = await self._store.write(_write)
        return _claim_from_row(updated) if updated else None

    # ------------------------------------------------------------------ pages

    async def list_pages(self) -> list[KnowledgePage]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute("SELECT * FROM knowledge_pages ORDER BY slug ASC").fetchall()

        return [_page_from_row(row) for row in await self._store.read(_query)]

    async def get_page(self, slug: str) -> KnowledgePage | None:
        def _query(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute("SELECT * FROM knowledge_pages WHERE slug = ?", (slug,)).fetchone()

        row = await self._store.read(_query)
        return _page_from_row(row) if row else None

    async def save_page(
        self,
        *,
        slug: str,
        kind: str,
        title: str,
        body_md: str,
        claim_ids: list[str],
        change_note: str = "",
    ) -> KnowledgePage:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> dict[str, Any]:
            existing = conn.execute(
                "SELECT * FROM knowledge_pages WHERE slug = ?", (slug,)
            ).fetchone()
            if existing is None:
                page_id = str(uuid4())
                version = 1
                conn.execute(
                    """
                    INSERT INTO knowledge_pages (
                        id, slug, kind, title, body_md, claim_ids, version, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        page_id,
                        slug,
                        kind,
                        title,
                        body_md,
                        json.dumps(claim_ids, ensure_ascii=False),
                        version,
                        now,
                    ),
                )
            else:
                page_id = existing["id"]
                version = int(existing["version"]) + 1
                conn.execute(
                    """
                    UPDATE knowledge_pages
                    SET title = ?, body_md = ?, claim_ids = ?, version = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        title,
                        body_md,
                        json.dumps(claim_ids, ensure_ascii=False),
                        version,
                        now,
                        page_id,
                    ),
                )
            conn.execute(
                """
                INSERT INTO knowledge_page_versions (
                    page_id, version, body_md, claim_ids, change_note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    page_id,
                    version,
                    body_md,
                    json.dumps(claim_ids, ensure_ascii=False),
                    change_note,
                    now,
                ),
            )
            return conn.execute("SELECT * FROM knowledge_pages WHERE id = ?", (page_id,)).fetchone()

        row = await self._store.write(_write)
        return _page_from_row(row)

    async def list_page_versions(self, slug: str) -> list[KnowledgePageVersion]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """
                SELECT v.*
                FROM knowledge_page_versions v
                JOIN knowledge_pages p ON p.id = v.page_id
                WHERE p.slug = ?
                ORDER BY v.version DESC
                """,
                (slug,),
            ).fetchall()

        rows = await self._store.read(_query)
        return [
            KnowledgePageVersion(
                page_id=row["page_id"],
                version=int(row["version"]),
                body_md=row["body_md"],
                claim_ids=_loads(row["claim_ids"], []),
                change_note=row["change_note"] or "",
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ skills

    async def replace_skills(self, skills: list[KnowledgeSkill]) -> None:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM knowledge_skills")
            for skill in skills:
                conn.execute(
                    """
                    INSERT INTO knowledge_skills (
                        skill_key, display, category, level, evidence_count,
                        last_used, claim_ids, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        skill.skill_key,
                        skill.display,
                        skill.category,
                        skill.level,
                        skill.evidence_count,
                        skill.last_used,
                        json.dumps(skill.claim_ids, ensure_ascii=False),
                        now,
                    ),
                )

        await self._store.write(_write)

    async def list_skills(self) -> list[KnowledgeSkill]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                "SELECT * FROM knowledge_skills ORDER BY level DESC, evidence_count DESC, skill_key"
            ).fetchall()

        rows = await self._store.read(_query)
        return [
            KnowledgeSkill(
                skill_key=row["skill_key"],
                display=row["display"],
                category=row["category"] or "",
                level=int(row["level"]),
                evidence_count=int(row["evidence_count"]),
                last_used=row["last_used"],
                claim_ids=_loads(row["claim_ids"], []),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ chunks & search

    async def replace_chunks(
        self,
        page_id: str,
        chunks: list[tuple[int, str, list[float] | None]],
        embedding_version: str = "",
    ) -> None:
        def _write(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM knowledge_chunks WHERE page_id = ?", (page_id,))
            for idx, text, vec in chunks:
                conn.execute(
                    """
                    INSERT INTO knowledge_chunks (
                        page_id, chunk_index, text, embedding, embedding_version
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (page_id, idx, text, _pack_vec(vec), embedding_version),
                )

        await self._store.write(_write)

    async def search_chunks(
        self,
        query: str,
        *,
        query_vector: list[float] | None = None,
        k: int = 5,
    ) -> list[WikiSearchHit]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """
                SELECT c.page_id, p.slug, p.title, c.chunk_index, c.text, c.embedding
                FROM knowledge_chunks c
                JOIN knowledge_pages p ON p.id = c.page_id
                """
            ).fetchall()

        rows = await self._store.read(_query)
        if not rows:
            return []

        tokens = {t for t in query.lower().split() if len(t) >= 2}
        q_arr = np.asarray(query_vector, dtype=np.float32) if query_vector else None
        q_norm = float(np.linalg.norm(q_arr)) if q_arr is not None else 0.0

        hits: list[WikiSearchHit] = []
        for row in rows:
            text_lower = row["text"].lower()
            kw_score = (
                sum(1 for t in tokens if t in text_lower) / max(len(tokens), 1) if tokens else 0.0
            )
            vec_score = 0.0
            if q_arr is not None and q_norm > 0 and row["embedding"]:
                c_arr = _unpack_vec(row["embedding"])
                if c_arr is not None and c_arr.shape == q_arr.shape:
                    c_norm = float(np.linalg.norm(c_arr))
                    if c_norm > 0:
                        vec_score = max(0.0, float(np.dot(q_arr, c_arr) / (q_norm * c_norm)))
            score = (0.65 * vec_score + 0.35 * kw_score) if vec_score > 0 else kw_score
            if score > 0:
                hits.append(
                    WikiSearchHit(
                        page_id=row["page_id"],
                        slug=row["slug"],
                        title=row["title"],
                        chunk_index=int(row["chunk_index"]),
                        text=row["text"],
                        score=round(score, 4),
                    )
                )
        hits.sort(key=lambda h: -h.score)
        return hits[:k]

    # ------------------------------------------------------------------ meta

    async def get_meta(self, key: str, default: Any = None) -> Any:
        def _query(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute("SELECT value FROM knowledge_meta WHERE key = ?", (key,)).fetchone()

        row = await self._store.read(_query)
        return _loads(row["value"], default) if row else default

    async def set_meta(self, key: str, value: Any) -> None:
        raw = json.dumps(value, ensure_ascii=False)

        def _write(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO knowledge_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, raw),
            )

        await self._store.write(_write)

    async def wiki_version(self) -> int:
        val = await self.get_meta("wiki_version", 0)
        try:
            return int(val)
        except (TypeError, ValueError):
            return 0

    async def bump_wiki_version(self) -> int:
        next_version = (await self.wiki_version()) + 1
        await self.set_meta("wiki_version", next_version)
        await self.set_meta("last_built_at", _utc_now_iso())
        return next_version
