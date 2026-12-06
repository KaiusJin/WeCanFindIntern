"""Shared semantic job search backed by EmbeddingGateway and VectorMatrixCache."""

from __future__ import annotations

import asyncio
import sqlite3
from collections import OrderedDict
from typing import Literal

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.recommendations.embeddings import EmbeddingConfig, EmbeddingGateway
from wecanfindintern.recommendations.vector_cache import vector_matrix_cache

SemanticSource = Literal["public", "waterloo_work"]

_QUERY_CACHE_MAX = 256
_DEFAULT_LIMIT = 200
_DEFAULT_MIN_SIMILARITY = 0.25


class SemanticSearchUnavailableError(RuntimeError):
    """Raised when semantic search is requested before embeddings are configured or ready."""


class SemanticSearchService:
    """Embeds a search query (with LRU cache) and retrieves Top-K job IDs via NumPy BLAS."""

    def __init__(
        self,
        catalog_store: SqliteStore,
        embedder: EmbeddingGateway | None = None,
    ) -> None:
        self.catalog_store = catalog_store
        self._embedder = embedder
        self._query_cache: OrderedDict[tuple[str, str], list[float]] = OrderedDict()

    def _resolve_embedder(self) -> EmbeddingGateway:
        if self._embedder is not None:
            return self._embedder
        config = EmbeddingConfig.from_env()
        if config is None:
            raise SemanticSearchUnavailableError(
                "Semantic search requires an embedding provider (configure Ollama, OpenAI, "
                "or Gemini embeddings in your environment)."
            )
        self._embedder = EmbeddingGateway(config)
        return self._embedder

    async def _embed_query(self, embedder: EmbeddingGateway, query: str) -> list[float]:
        key = (embedder.config.version, query.strip().lower())
        cached = self._query_cache.get(key)
        if cached is not None:
            self._query_cache.move_to_end(key)
            return cached
        try:
            vectors = await asyncio.wait_for(
                asyncio.to_thread(embedder.embed_texts, [query]),
                timeout=15.0,
            )
        except TimeoutError as exc:
            raise SemanticSearchUnavailableError(
                "Embedding service timed out. Make sure Ollama or your embedding API is reachable."
            ) from exc
        except Exception as exc:
            raise SemanticSearchUnavailableError(
                f"Could not generate query embedding: {exc}"
            ) from exc
        if not vectors or not vectors[0]:
            raise SemanticSearchUnavailableError("Embedding service returned an empty vector.")
        vector = vectors[0]
        self._query_cache[key] = vector
        self._query_cache.move_to_end(key)
        while len(self._query_cache) > _QUERY_CACHE_MAX:
            self._query_cache.popitem(last=False)
        return vector

    async def search(
        self,
        query: str,
        *,
        source: SemanticSource,
        limit: int = _DEFAULT_LIMIT,
        min_similarity: float = _DEFAULT_MIN_SIMILARITY,
    ) -> dict[str, float]:
        """Return ``{job_id: similarity_score}`` ordered by descending similarity."""

        cleaned = (query or "").strip()
        if not cleaned:
            return {}
        embedder = self._resolve_embedder()
        config = embedder.config

        def _check_corpus(conn: sqlite3.Connection) -> tuple[str, int]:
            ver_row = conn.execute(
                "SELECT corpus_version FROM recommendation_corpus_state "
                "WHERE state_key = 'default';"
            ).fetchone()
            corpus_version = str(ver_row["corpus_version"]) if ver_row else "0"
            count_row = conn.execute(
                """SELECT COUNT(*) AS cnt
                FROM recommendation_chunk_embeddings e
                JOIN recommendation_chunks c ON c.id = e.chunk_id
                JOIN recommendation_documents d ON d.id = c.document_id
                WHERE e.provider = ? AND e.model = ? AND e.dimensions = ?
                  AND c.chunk_index = 0
                  AND d.source = ?;""",
                (config.provider, config.model, config.dimensions, source),
            ).fetchone()
            return corpus_version, int(count_row["cnt"]) if count_row else 0

        corpus_version, indexed_count = await self.catalog_store.read(_check_corpus)
        if indexed_count == 0:
            raise SemanticSearchUnavailableError(
                "Semantic search index is still building for this job board. "
                "Try again once background embeddings finish, or switch off Semantic Search."
            )

        query_embedding = await self._embed_query(embedder, cleaned)

        def _search(conn: sqlite3.Connection) -> list[dict[str, object]]:
            return vector_matrix_cache.search_sync(
                conn,
                source=source,
                config=config,
                corpus_version=f"{corpus_version}:{indexed_count}",
                query_embedding=query_embedding,
                allowed_doc_ids=None,
                limit=limit,
            )

        hits = await self.catalog_store.read(_search)
        return {
            str(hit["source_job_id"]): float(hit["semantic_score"])
            for hit in hits
            if float(hit["semantic_score"]) >= min_similarity
        }
