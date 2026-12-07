"""Incremental builder for SQLite recommendation retrieval documents and BLOB embeddings."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from wecanfindintern.db.helpers import dumps_json, loads_json, utc_now_iso
from wecanfindintern.db.sqlite import WRITE_PRIORITY_BACKGROUND, SqliteStore
from wecanfindintern.llm.embeddings import EmbeddingConfig, EmbeddingGateway
from wecanfindintern.recommendations.documents import (
    DOCUMENT_VERSION,
    RecommendationDocument,
    build_public_document,
    build_waterloo_document,
)
from wecanfindintern.recommendations.vector_cache import (
    encode_vector_blob,
    vector_matrix_cache,
)

DOCUMENT_BATCH_SIZE = 50

logger = logging.getLogger(__name__)

# The primary chunk starts with title, company, skills and location, then the full
# description. Embedding cost grows with length, and the opening carries the role
# signal, so only this many characters are embedded (about 40% less text overall).
EMBED_TEXT_CHARS = 1500


@dataclass(slots=True)
class IndexReport:
    scanned: int = 0
    updated: int = 0
    skipped: int = 0
    chunks_written: int = 0
    chunks_embedded: int = 0
    embedding_errors: int = 0
    indexing_errors: int = 0


def _decode_job_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "skill_tags": loads_json(row.get("skill_tags"), []) or [],
    }


def _sync_chunks_sync(
    conn: sqlite3.Connection, document_id: int, chunks: list[str]
) -> list[tuple[int, str]]:
    """Preserve embeddings for unchanged chunks during metadata/version refreshes."""

    existing_rows = conn.execute(
        "SELECT id, chunk_index, chunk_hash FROM recommendation_chunks WHERE document_id = ?;",
        (document_id,),
    ).fetchall()
    existing = {int(row["chunk_index"]): row for row in existing_rows}
    changed: list[tuple[int, str]] = []
    for index, text in enumerate(chunks):
        chunk_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        current = existing.get(index)
        if current is not None and current["chunk_hash"] == chunk_hash:
            continue
        if current is not None:
            conn.execute("DELETE FROM recommendation_chunks WHERE id = ?;", (current["id"],))
        inserted = conn.execute(
            """INSERT INTO recommendation_chunks (
                document_id, chunk_index, chunk_type, chunk_text, chunk_hash
            ) VALUES (?, ?, 'description', ?, ?) RETURNING id;""",
            (document_id, index, text, chunk_hash),
        ).fetchone()
        changed.append((int(inserted["id"]), text))
    conn.execute(
        "DELETE FROM recommendation_chunks WHERE document_id = ? AND chunk_index >= ?;",
        (document_id, len(chunks)),
    )
    return changed


def _upsert_document_sync(
    conn: sqlite3.Connection,
    *,
    source: str,
    document: RecommendationDocument,
    now: str,
) -> tuple[bool, list[tuple[int, str]]]:
    existing = conn.execute(
        """SELECT id, content_hash, index_version FROM recommendation_documents
        WHERE source = ? AND source_job_id = ?;""",
        (source, document.source_job_id),
    ).fetchone()
    if (
        existing is not None
        and existing["content_hash"] == document.content_hash
        and existing["index_version"] == DOCUMENT_VERSION
    ):
        return False, []

    row_result = conn.execute(
        """INSERT INTO recommendation_documents (
            source, source_job_id, public_job_id, content_hash, title, role_family,
            normalized_skills, requirement_tags, document_text,
            metadata, index_version, indexed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (source, source_job_id) DO UPDATE SET
            public_job_id = excluded.public_job_id,
            content_hash = excluded.content_hash,
            title = excluded.title,
            role_family = excluded.role_family,
            normalized_skills = excluded.normalized_skills,
            requirement_tags = excluded.requirement_tags,
            document_text = excluded.document_text,
            metadata = excluded.metadata,
            index_version = excluded.index_version,
            indexed_at = excluded.indexed_at
        RETURNING id;""",
        (
            source,
            document.source_job_id,
            document.public_job_id,
            document.content_hash,
            document.title,
            document.role_family,
            dumps_json(document.normalized_skills),
            dumps_json(document.requirement_tags),
            document.document_text,
            dumps_json(document.metadata),
            DOCUMENT_VERSION,
            now,
        ),
    ).fetchone()
    document_id = int(row_result["id"])
    conn.execute(
        "DELETE FROM recommendation_document_skills WHERE document_id = ?;",
        (document_id,),
    )
    if document.normalized_skills:
        conn.executemany(
            "INSERT OR IGNORE INTO recommendation_document_skills (document_id, skill) "
            "VALUES (?, ?);",
            [(document_id, skill) for skill in document.normalized_skills],
        )
    chunks = _sync_chunks_sync(conn, document_id, document.chunks)
    return True, chunks


class RecommendationIndexer:
    def __init__(
        self,
        store: SqliteStore,
        *,
        embedder: EmbeddingGateway | None = None,
        page_size: int = 100,
        embedding_batch_size: int = 64,
        on_config_updated: Callable[[], None] | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.page_size = page_size
        self.embedding_batch_size = embedding_batch_size
        self._on_config_updated = on_config_updated
        self.last_error: str | None = None
        self.last_error_at: str | None = None
        self.last_embedded_at: str | None = None

    def bind_trigger(self, callback: Callable[[], None]) -> None:
        """Register a scheduler wakeup callback invoked when embedding config changes."""

        self._on_config_updated = callback

    def update_embedding_config(self, config: EmbeddingConfig | None) -> bool:
        """Apply a new embedding profile and trigger background re-indexing if changed."""

        current = self.embedder.config if self.embedder is not None else None
        if current == config:
            return False
        self.embedder = EmbeddingGateway(config) if config is not None else None
        self.last_error = self.last_error_at = None
        if self._on_config_updated is not None:
            self._on_config_updated()
        return True

    def _record_error(self, error: Exception) -> None:
        message = f"{type(error).__name__}: {error}"[:500]
        if message != self.last_error:
            logger.warning("Embedding failed (%s): %s", self._config_label(), message)
        self.last_error = message
        self.last_error_at = utc_now_iso()

    def _config_label(self) -> str:
        cfg = self.embedder.config if self.embedder is not None else None
        return f"{cfg.provider}/{cfg.model}/{cfg.dimensions}" if cfg else "none"

    async def status(self) -> dict[str, Any]:
        """Progress of document indexing and embedding for the current model."""

        cfg = self.embedder.config if self.embedder is not None else None

        def _read(conn: sqlite3.Connection) -> dict[str, Any]:
            documents = conn.execute(
                "SELECT count(*) AS n FROM recommendation_chunks WHERE chunk_index = 0;"
            ).fetchone()["n"]
            queued = conn.execute(
                "SELECT count(*) AS n FROM recommendation_index_queue;"
            ).fetchone()["n"]
            embedded = 0
            if cfg is not None:
                embedded = conn.execute(
                    """SELECT count(*) AS n FROM recommendation_chunks c
                    JOIN recommendation_chunk_embeddings e ON e.chunk_id = c.id
                    WHERE c.chunk_index = 0 AND e.provider = ? AND e.model = ?
                      AND e.dimensions = ?;""",
                    (cfg.provider, cfg.model, cfg.dimensions),
                ).fetchone()["n"]
            return {"documents": documents, "queued": queued, "embedded": embedded}

        counts = await self.store.read(_read)
        if cfg is None:
            state = "not_configured"
        elif self.last_error:
            state = "error"
        elif counts["queued"] or counts["embedded"] < counts["documents"]:
            state = "indexing"
        else:
            state = "ready"
        return {
            "state": state,
            "provider": cfg.provider if cfg else None,
            "model": cfg.model if cfg else None,
            "dimensions": cfg.dimensions if cfg else None,
            **counts,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "last_embedded_at": self.last_embedded_at,
        }

    async def _bump_corpus_version(self) -> None:
        now = utc_now_iso()
        await self.store.write(
            lambda conn: conn.execute(
                """UPDATE recommendation_corpus_state
                SET corpus_version = corpus_version + 1, updated_at = ?
                WHERE state_key = 'default';""",
                (now,),
            ),
            priority=WRITE_PRIORITY_BACKGROUND,
        )
        vector_matrix_cache.invalidate()

    async def enqueue_stale_public_documents(self) -> int:
        """Queue jobs whose derived document is absent or on an old version."""

        now = utc_now_iso()

        def _op(conn: sqlite3.Connection) -> int:
            rows = conn.execute(
                """INSERT INTO recommendation_index_queue(
                    public_job_id, queued_at, attempts, last_error
                )
                SELECT j.job_id, ?, 0, NULL
                FROM jobs j
                LEFT JOIN recommendation_documents d
                  ON d.source = 'public' AND d.public_job_id = j.job_id
                WHERE d.id IS NULL OR d.index_version <> ?
                ON CONFLICT(public_job_id) DO UPDATE SET
                    queued_at = excluded.queued_at,
                    attempts = 0,
                    last_error = NULL
                RETURNING public_job_id;""",
                (now, DOCUMENT_VERSION),
            ).fetchall()
            return len(rows)

        return await self.store.write(_op, priority=WRITE_PRIORITY_BACKGROUND)

    async def index_public_jobs(self, *, limit: int | None = None) -> IndexReport:
        report = IndexReport()
        after_id = 0
        while limit is None or report.scanned < limit:
            page_limit = min(self.page_size, limit - report.scanned) if limit else self.page_size
            rows = await self._load_public_page(after_id=after_id, limit=page_limit)
            if not rows:
                break
            after_id = int(rows[-1]["internal_id"])
            documents = [
                (row["job_id"], build_public_document(_decode_job_row(row))) for row in rows
            ]
            report.scanned += len(documents)

            pending_chunks: list[tuple[int, str]] = []
            for start in range(0, len(documents), DOCUMENT_BATCH_SIZE):
                batch = documents[start : start + DOCUMENT_BATCH_SIZE]
                now = utc_now_iso()

                def _write_batch(
                    conn: sqlite3.Connection,
                    items: list[tuple[str, RecommendationDocument]] = batch,
                    ts: str = now,
                ) -> tuple[int, int, int, list[tuple[int, str]]]:
                    upd = skip = c_written = 0
                    primary_chunks: list[tuple[int, str]] = []
                    for job_id, doc in items:
                        changed, chunks = _upsert_document_sync(
                            conn, source="public", document=doc, now=ts
                        )
                        if changed:
                            upd += 1
                            c_written += len(chunks)
                            if chunks:
                                primary_chunks.append(chunks[0])
                        else:
                            skip += 1
                        conn.execute(
                            "DELETE FROM recommendation_index_queue WHERE public_job_id = ?;",
                            (job_id,),
                        )
                    return upd, skip, c_written, primary_chunks

                upd, skip, c_written, batch_chunks = await self.store.write(
                    _write_batch, priority=WRITE_PRIORITY_BACKGROUND
                )
                report.updated += upd
                report.skipped += skip
                report.chunks_written += c_written
                pending_chunks.extend(batch_chunks)
                await asyncio.sleep(0)

            if self.embedder is not None and pending_chunks:
                try:
                    report.chunks_embedded += await self._embed_chunks(pending_chunks)
                except Exception:
                    report.embedding_errors += len(pending_chunks)

            if len(rows) < page_limit:
                break

        if report.updated or report.chunks_embedded:
            await self._bump_corpus_version()
        return report

    async def index_pending(self, *, limit: int = 100, max_attempts: int = 5) -> IndexReport:
        """Process retryable queue entries in small batches without blocking the writer."""

        report = IndexReport()

        def _read_pending(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """SELECT j.id AS internal_id, j.job_id, j.title, j.company_name,
                          j.location_text, j.work_mode, j.job_category, j.skill_tags,
                          j.date_posted, j.description
                FROM recommendation_index_queue q
                JOIN jobs j ON j.job_id = q.public_job_id
                WHERE q.attempts < ?
                ORDER BY q.queued_at, q.public_job_id
                LIMIT ?;""",
                (max_attempts, limit),
            ).fetchall()

        rows = await self.store.read(_read_pending)
        if not rows:
            return report

        # Build documents in Python outside any DB transaction.
        prepared: list[tuple[str, RecommendationDocument]] = []
        for row in rows:
            report.scanned += 1
            try:
                prepared.append((row["job_id"], build_public_document(_decode_job_row(row))))
            except Exception as error:
                await self._record_queue_failure(row["job_id"], error)
                report.indexing_errors += 1

        pending_embeddings: list[tuple[str, int, str]] = []
        completed_job_ids: list[str] = []

        for start in range(0, len(prepared), DOCUMENT_BATCH_SIZE):
            batch = prepared[start : start + DOCUMENT_BATCH_SIZE]
            now = utc_now_iso()

            def _write_batch(
                conn: sqlite3.Connection,
                items: list[tuple[str, RecommendationDocument]] = batch,
                ts: str = now,
            ) -> tuple[int, int, int, list[tuple[str, int, str]], list[str]]:
                upd = skip = c_written = 0
                to_embed: list[tuple[str, int, str]] = []
                done_ids: list[str] = []
                for job_id, doc in items:
                    changed, chunks = _upsert_document_sync(
                        conn, source="public", document=doc, now=ts
                    )
                    upd += int(changed)
                    skip += int(not changed)
                    c_written += len(chunks)
                    if self.embedder is not None and chunks:
                        to_embed.append((job_id, chunks[0][0], chunks[0][1]))
                    else:
                        done_ids.append(job_id)
                return upd, skip, c_written, to_embed, done_ids

            try:
                upd, skip, c_written, to_embed, done_ids = await self.store.write(
                    _write_batch, priority=WRITE_PRIORITY_BACKGROUND
                )
                report.updated += upd
                report.skipped += skip
                report.chunks_written += c_written
                pending_embeddings.extend(to_embed)
                completed_job_ids.extend(done_ids)
            except Exception as error:
                for job_id, _ in batch:
                    await self._record_queue_failure(job_id, error)
                    report.indexing_errors += 1
            await asyncio.sleep(0)

        if self.embedder is not None and pending_embeddings:
            try:
                chunks_only = [(cid, text) for _, cid, text in pending_embeddings]
                report.chunks_embedded += await self._embed_chunks(chunks_only)
                completed_job_ids.extend(job_id for job_id, _, _ in pending_embeddings)
            except Exception as error:
                for job_id, _, _ in pending_embeddings:
                    await self._record_queue_failure(job_id, error)
                report.embedding_errors += len(pending_embeddings)

        if completed_job_ids:

            def _clear_queue(conn: sqlite3.Connection) -> None:
                conn.executemany(
                    "DELETE FROM recommendation_index_queue WHERE public_job_id = ?;",
                    [(jid,) for jid in completed_job_ids],
                )

            await self.store.write(_clear_queue, priority=WRITE_PRIORITY_BACKGROUND)

        if report.updated or report.chunks_embedded:
            await self._bump_corpus_version()
        return report

    async def index_waterloo_jobs(self, items: list[dict[str, Any]]) -> IndexReport:
        report = IndexReport()
        documents: list[RecommendationDocument] = []
        for item in items:
            if not item.get("source_job_id"):
                continue
            report.scanned += 1
            documents.append(build_waterloo_document(item))

        pending_chunks: list[tuple[int, str]] = []
        for start in range(0, len(documents), DOCUMENT_BATCH_SIZE):
            batch = documents[start : start + DOCUMENT_BATCH_SIZE]
            now = utc_now_iso()

            def _write_batch(
                conn: sqlite3.Connection,
                docs: list[RecommendationDocument] = batch,
                ts: str = now,
            ) -> tuple[int, int, int, list[tuple[int, str]]]:
                upd = skip = c_written = 0
                chunks_out: list[tuple[int, str]] = []
                for doc in docs:
                    changed, chunks = _upsert_document_sync(
                        conn, source="waterloo_work", document=doc, now=ts
                    )
                    upd += int(changed)
                    skip += int(not changed)
                    c_written += len(chunks)
                    if chunks:
                        chunks_out.append(chunks[0])
                return upd, skip, c_written, chunks_out

            upd, skip, c_written, chunks_out = await self.store.write(
                _write_batch, priority=WRITE_PRIORITY_BACKGROUND
            )
            report.updated += upd
            report.skipped += skip
            report.chunks_written += c_written
            pending_chunks.extend(chunks_out)
            await asyncio.sleep(0)

        if self.embedder is not None and pending_chunks:
            try:
                report.chunks_embedded += await self._embed_chunks(pending_chunks)
            except Exception:
                report.embedding_errors += len(pending_chunks)

        if report.updated or report.chunks_embedded:
            await self._bump_corpus_version()
        return report

    async def _record_queue_failure(self, public_job_id: Any, error: Exception) -> None:
        now = utc_now_iso()
        await self.store.write(
            lambda conn: conn.execute(
                """UPDATE recommendation_index_queue
                SET attempts = attempts + 1, last_error = ?, queued_at = ?
                WHERE public_job_id = ?;""",
                (str(error)[:1000], now, str(public_job_id)),
            ),
            priority=WRITE_PRIORITY_BACKGROUND,
        )

    async def embed_missing_primary_chunks(self, *, limit: int | None = None) -> IndexReport:
        """Embed the designated primary chunk for documents missing that vector."""

        report = IndexReport()
        if self.embedder is None:
            return report
        cfg = self.embedder.config
        remaining = limit
        while remaining is None or remaining > 0:
            batch_limit = self.embedding_batch_size
            if remaining is not None:
                batch_limit = min(batch_limit, remaining)

            def _read_missing(
                conn: sqlite3.Connection, lim: int = batch_limit
            ) -> list[dict[str, Any]]:
                return conn.execute(
                    """SELECT c.id, c.chunk_text FROM recommendation_chunks c
                    WHERE c.chunk_index = 0 AND NOT EXISTS (
                        SELECT 1 FROM recommendation_chunk_embeddings e
                        WHERE e.chunk_id = c.id AND e.provider = ? AND e.model = ?
                          AND e.dimensions = ?
                    ) ORDER BY c.id DESC LIMIT ?;""",
                    (cfg.provider, cfg.model, cfg.dimensions, lim),
                ).fetchall()

            rows = await self.store.read(_read_missing)
            if not rows:
                break
            chunks = [(int(row["id"]), str(row["chunk_text"])) for row in rows]
            report.scanned += len(chunks)
            try:
                report.chunks_embedded += await self._embed_chunks(chunks)
            except Exception:
                report.embedding_errors += len(chunks)
                break
            if remaining is not None:
                remaining -= len(chunks)
        if report.chunks_embedded:
            await self._bump_corpus_version()
        return report

    async def _load_public_page(self, *, after_id: int, limit: int) -> list[dict[str, Any]]:
        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """SELECT id AS internal_id, job_id, title, company_name, location_text,
                          work_mode, job_category, skill_tags, date_posted, description
                FROM jobs
                WHERE id > ?
                ORDER BY id
                LIMIT ?;""",
                (after_id, limit),
            ).fetchall()

        return await self.store.read(_read)

    async def _embed_chunks(self, chunks: list[tuple[int, str]]) -> int:
        embedder = self.embedder
        if embedder is None:
            return 0
        embedded = 0
        cfg = embedder.config
        for start in range(0, len(chunks), self.embedding_batch_size):
            batch = chunks[start : start + self.embedding_batch_size]
            # External AI embedding call strictly outside any SQLite transaction.
            try:
                vectors = await asyncio.to_thread(
                    embedder.embed_texts, [text[:EMBED_TEXT_CHARS] for _, text in batch]
                )
            except Exception as error:
                self._record_error(error)
                raise
            self.last_error = self.last_error_at = None
            self.last_embedded_at = utc_now_iso()
            now = utc_now_iso()
            rows_to_write = [
                (
                    chunk_id,
                    cfg.provider,
                    cfg.model,
                    cfg.dimensions,
                    encode_vector_blob(vector),
                    cfg.version,
                    now,
                )
                for (chunk_id, _), vector in zip(batch, vectors, strict=True)
            ]

            def _write_vectors(
                conn: sqlite3.Connection,
                payload: list[tuple[Any, ...]] = rows_to_write,
            ) -> int:
                conn.executemany(
                    """INSERT INTO recommendation_chunk_embeddings (
                        chunk_id, provider, model, dimensions, embedding,
                        embedding_version, embedded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (chunk_id, provider, model, dimensions) DO UPDATE SET
                        embedding = excluded.embedding,
                        embedding_version = excluded.embedding_version,
                        embedded_at = excluded.embedded_at;""",
                    payload,
                )
                return len(payload)

            embedded += await self.store.write(_write_vectors, priority=WRITE_PRIORITY_BACKGROUND)
        return embedded
