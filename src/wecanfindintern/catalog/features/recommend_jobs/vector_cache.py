"""Lazy-loaded, corpus-versioned NumPy vector cache for SQLite BLOB embeddings."""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from wecanfindintern.catalog.features.recommend_jobs.embeddings import EmbeddingConfig


def encode_vector_blob(vector: list[float]) -> bytes:
    """Serialize a normalized float vector into compact little-endian float32 bytes."""

    return np.asarray(vector, dtype="<f4").tobytes()


@dataclass(slots=True)
class _CachedMatrix:
    corpus_version: str
    doc_ids: np.ndarray  # int64, shape (N,)
    source_job_ids: list[str]
    matrix: np.ndarray  # float32, shape (N, D)
    last_used: float


class VectorMatrixCache:
    """Thread-safe in-memory NumPy matrix cache backed by catalog.sqlite3 BLOBs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str, str, int], _CachedMatrix] = {}

    def invalidate(self) -> None:
        with self._lock:
            self._entries.clear()

    def evict_idle(self, *, max_idle_seconds: float = 600.0) -> int:
        now = time.monotonic()
        evicted = 0
        with self._lock:
            stale_keys = [
                key
                for key, entry in self._entries.items()
                if now - entry.last_used >= max_idle_seconds
            ]
            for key in stale_keys:
                del self._entries[key]
                evicted += 1
        return evicted

    def _load_matrix(
        self,
        conn: sqlite3.Connection,
        *,
        source: str,
        config: EmbeddingConfig,
        corpus_version: str,
    ) -> _CachedMatrix:
        rows = conn.execute(
            """SELECT d.id AS doc_id, d.source_job_id, e.embedding
            FROM recommendation_chunk_embeddings e
            JOIN recommendation_chunks c ON c.id = e.chunk_id
            JOIN recommendation_documents d ON d.id = c.document_id
            WHERE e.provider = ? AND e.model = ? AND e.dimensions = ?
              AND c.chunk_index = 0
              AND d.source = ?
            ORDER BY d.id;""",
            (config.provider, config.model, config.dimensions, source),
        ).fetchall()
        expected_bytes = config.dimensions * 4
        valid_rows = [
            row
            for row in rows
            if isinstance(row["embedding"], (bytes, bytearray, memoryview))
            and len(row["embedding"]) == expected_bytes
        ]
        if not valid_rows:
            return _CachedMatrix(
                corpus_version=corpus_version,
                doc_ids=np.empty(0, dtype=np.int64),
                source_job_ids=[],
                matrix=np.empty((0, config.dimensions), dtype=np.float32),
                last_used=time.monotonic(),
            )
        doc_ids = np.fromiter(
            (int(row["doc_id"]) for row in valid_rows),
            dtype=np.int64,
            count=len(valid_rows),
        )
        source_job_ids = [str(row["source_job_id"]) for row in valid_rows]
        raw = b"".join(bytes(row["embedding"]) for row in valid_rows)
        matrix = np.frombuffer(raw, dtype="<f4").reshape(len(valid_rows), config.dimensions)
        # Ensure contiguous native-endian float32 for BLAS dot product.
        matrix = np.ascontiguousarray(matrix, dtype=np.float32)
        return _CachedMatrix(
            corpus_version=corpus_version,
            doc_ids=doc_ids,
            source_job_ids=source_job_ids,
            matrix=matrix,
            last_used=time.monotonic(),
        )

    def search_sync(
        self,
        conn: sqlite3.Connection,
        *,
        source: str,
        config: EmbeddingConfig,
        corpus_version: str,
        query_embedding: list[float],
        allowed_doc_ids: set[int] | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        key = (source, config.provider, config.model, config.dimensions)
        with self._lock:
            entry = self._entries.get(key)
        if entry is None or entry.corpus_version != corpus_version:
            entry = self._load_matrix(
                conn, source=source, config=config, corpus_version=corpus_version
            )
            with self._lock:
                self._entries[key] = entry
        else:
            entry.last_used = time.monotonic()

        if entry.matrix.shape[0] == 0:
            return []

        q = np.asarray(query_embedding, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if norm > 0.0:
            q = q / norm

        if allowed_doc_ids is not None:
            if not allowed_doc_ids:
                return []
            mask = np.isin(
                entry.doc_ids,
                np.fromiter(allowed_doc_ids, dtype=np.int64, count=len(allowed_doc_ids)),
            )
            indices = np.flatnonzero(mask)
            if indices.size == 0:
                return []
            scores = entry.matrix[indices] @ q
            k = min(limit, indices.size)
            if k < indices.size:
                top_local = np.argpartition(scores, -k)[-k:]
                top_local = top_local[np.argsort(scores[top_local])[::-1]]
            else:
                top_local = np.argsort(scores)[::-1]
            return [
                {
                    "source_job_id": entry.source_job_ids[int(indices[i])],
                    "semantic_score": float(scores[i]),
                }
                for i in top_local
            ]

        scores = entry.matrix @ q
        n = scores.shape[0]
        k = min(limit, n)
        if k < n:
            top = np.argpartition(scores, -k)[-k:]
            top = top[np.argsort(scores[top])[::-1]]
        else:
            top = np.argsort(scores)[::-1]
        return [
            {
                "source_job_id": entry.source_job_ids[int(i)],
                "semantic_score": float(scores[i]),
            }
            for i in top
        ]


vector_matrix_cache = VectorMatrixCache()
