"""Fixed-query hybrid retrieval over SQLite FTS5 and NumPy normalized vector dot-product."""

from __future__ import annotations

import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np

from wecanfindintern.catalog.models import JobListItem
from wecanfindintern.catalog.projection import JOB_SELECT, job_list_item
from wecanfindintern.db.helpers import build_fts5_query, in_clause, loads_json
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.domain.classification import normalize_tag
from wecanfindintern.llm.embeddings import EmbeddingConfig
from wecanfindintern.recommendations.vector_cache import vector_matrix_cache

RRF_K = 60
LEXICAL_LIMIT = 200
SEMANTIC_RRF_WEIGHT = 0.7
LEXICAL_FLOOR_RATIO = 0.5


@dataclass(frozen=True, slots=True)
class RecommendationFilters:
    """Eligibility constraints applied before retrieval ranking and truncation."""

    target_roles: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    work_modes: tuple[str, ...] = ()
    opportunity_types: tuple[str, ...] = ()


class RecommendationRepository:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    async def available(self) -> bool:
        def _read(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type='table' AND name='recommendation_documents';"
            ).fetchone()
            return row is not None

        return await self.store.read(_read)

    async def corpus_version(self) -> str:
        if not await self.available():
            return "unindexed"

        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                """SELECT corpus_version, updated_at
                FROM recommendation_corpus_state WHERE state_key = 'default';"""
            ).fetchone()

        row = await self.store.read(_read)
        return f"{row['corpus_version']}:{row['updated_at']}" if row else "0"

    async def has_embeddings(self, config: EmbeddingConfig, *, source: str | None = None) -> bool:
        if not await self.available():
            return False

        def _read(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                """SELECT count(c.id) AS total_chunks, count(e.chunk_id) AS embedded_chunks
                FROM recommendation_chunks c
                JOIN recommendation_documents d ON d.id = c.document_id
                LEFT JOIN recommendation_chunk_embeddings e
                  ON e.chunk_id = c.id AND e.provider = ? AND e.model = ?
                 AND e.dimensions = ?
                WHERE c.chunk_index = 0
                  AND (? IS NULL OR d.source = ?);""",
                (config.provider, config.model, config.dimensions, source, source),
            ).fetchone()
            if not row:
                return False
            total = int(row["total_chunks"] or 0)
            embedded = int(row["embedded_chunks"] or 0)
            return embedded >= max(1, math.ceil(total * 0.95))

        return await self.store.read(_read)

    async def recall_public(
        self,
        *,
        query_text: str,
        skills: list[str],
        exclude_public_ids: list[UUID],
        query_embedding: list[float] | None,
        limit: int,
        embedding_config: EmbeddingConfig | None = None,
        filters: RecommendationFilters | None = None,
    ) -> list[dict[str, Any]]:
        if not await self.available():
            return []
        lexical = await self._lexical_source(
            source="public", query_text=query_text, skills=skills, filters=filters
        )
        semantic = (
            await self._semantic_source(
                "public", query_embedding, embedding_config, filters=filters
            )
            if query_embedding is not None and embedding_config is not None
            else []
        )
        fused: dict[str, float] = defaultdict(float)
        evidence: dict[str, dict[str, Any]] = defaultdict(dict)
        for rank, row in enumerate(lexical, start=1):
            job_id = row["source_job_id"]
            fused[job_id] += 1.0 / (RRF_K + rank)
            evidence[job_id]["lexical_rank"] = rank
            evidence[job_id]["lexical_score"] = float(row["score"] or 0)
        for rank, row in enumerate(semantic, start=1):
            job_id = row["source_job_id"]
            fused[job_id] += SEMANTIC_RRF_WEIGHT / (RRF_K + rank)
            evidence[job_id]["semantic_rank"] = rank
            evidence[job_id]["semantic_score"] = float(row["semantic_score"] or 0)
        ranked_ids = _ranked_ids_with_lexical_floor(
            lexical=lexical,
            fused=fused,
            excluded={str(value) for value in exclude_public_ids},
            limit=limit,
        )
        if not ranked_ids:
            return []
        details = await self._load_public_details(ranked_ids)
        by_id = {str(row["job_id"]): row for row in details}
        results: list[dict[str, Any]] = []
        for job_id in ranked_ids:
            row = by_id.get(job_id)
            if row is None:
                continue
            item: JobListItem = job_list_item(row)
            retrieval = evidence[job_id]
            retrieval["rrf_score"] = fused[job_id]
            sources = []
            if "lexical_rank" in retrieval:
                sources.append("full_text")
            if "semantic_rank" in retrieval:
                sources.append("vector")
            results.append(
                {
                    "item": item,
                    "description": row["description_excerpt"],
                    "url": row["application_url"],
                    "retrieval": retrieval,
                    "retrieval_sources": sources,
                }
            )
        return results

    async def recall_waterloo(
        self,
        *,
        query_text: str,
        skills: list[str],
        exclude_external_ids: list[str],
        query_embedding: list[float] | None,
        limit: int,
        embedding_config: EmbeddingConfig | None = None,
        filters: RecommendationFilters | None = None,
    ) -> list[dict[str, Any]]:
        if not await self.available():
            return []
        lexical = await self._lexical_source(
            source="waterloo_work",
            query_text=query_text,
            skills=skills,
            filters=filters,
        )
        semantic = (
            await self._semantic_source(
                "waterloo_work", query_embedding, embedding_config, filters=filters
            )
            if query_embedding is not None and embedding_config is not None
            else []
        )
        fused: dict[str, float] = defaultdict(float)
        evidence: dict[str, dict[str, Any]] = defaultdict(dict)
        for rank, row in enumerate(lexical, start=1):
            job_id = row["source_job_id"]
            fused[job_id] += 1.0 / (RRF_K + rank)
            evidence[job_id].update(lexical_rank=rank, lexical_score=float(row["score"] or 0))
        for rank, row in enumerate(semantic, start=1):
            job_id = row["source_job_id"]
            fused[job_id] += SEMANTIC_RRF_WEIGHT / (RRF_K + rank)
            evidence[job_id].update(
                semantic_rank=rank,
                semantic_score=float(row["semantic_score"] or 0),
            )
        excluded = set(exclude_external_ids)
        ranked_ids = _ranked_ids_with_lexical_floor(
            lexical=lexical,
            fused=fused,
            excluded=excluded,
            limit=limit,
        )
        if not ranked_ids:
            return []
        clause, params = in_clause(ranked_ids)

        def _read_waterloo(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                f"""SELECT source_job_id, title, role_family, normalized_skills,
                          requirement_tags, document_text, metadata
                FROM recommendation_documents
                WHERE source = 'waterloo_work' AND source_job_id IN {clause};""",
                params,
            ).fetchall()

        rows = await self.store.read(_read_waterloo)
        by_id = {row["source_job_id"]: row for row in rows}
        results: list[dict[str, Any]] = []
        for job_id in ranked_ids:
            row = by_id.get(job_id)
            if row is None:
                continue
            retrieval = evidence[job_id]
            retrieval["rrf_score"] = fused[job_id]
            sources = []
            if "lexical_rank" in retrieval:
                sources.append("full_text")
            if "semantic_rank" in retrieval:
                sources.append("vector")
            results.append(
                {
                    **_waterloo_document_item(row),
                    "retrieval": retrieval,
                    "retrieval_sources": sources,
                }
            )
        return results

    async def semantic_recall(
        self,
        *,
        source: str,
        query_embedding: list[float],
        embedding_config: EmbeddingConfig,
        limit: int,
        filters: RecommendationFilters | None = None,
        min_similarity: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Vector-only recall: nearest indexed jobs to ``query_embedding``.

        Public jobs come back as catalog list items, WaterlooWorks jobs in the
        ``recall_waterloo`` shape; each carries ``semantic_score``.
        """

        if not query_embedding or not await self.available():
            return []
        hits = await self._semantic_source(
            source, query_embedding, embedding_config, filters=filters
        )
        scores = {
            str(hit["source_job_id"]): float(hit["semantic_score"] or 0.0)
            for hit in hits
            if float(hit["semantic_score"] or 0.0) >= min_similarity
        }
        ranked_ids = list(scores)[:limit]
        if not ranked_ids:
            return []
        if source == "public":
            details = await self._load_public_details(ranked_ids)
            by_id = {str(row["job_id"]): row for row in details}
            items = {
                job_id: {
                    **job_list_item(by_id[job_id]).model_dump(mode="json"),
                    "description": by_id[job_id]["description_excerpt"],
                }
                for job_id in ranked_ids
                if job_id in by_id
            }
        else:
            clause, params = in_clause(ranked_ids)

            def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
                return conn.execute(
                    f"""SELECT source_job_id, title, role_family, normalized_skills,
                              requirement_tags, document_text, metadata
                    FROM recommendation_documents
                    WHERE source = ? AND source_job_id IN {clause};""",
                    [source, *params],
                ).fetchall()

            items = {
                str(row["source_job_id"]): _waterloo_document_item(row)
                for row in await self.store.read(_read)
            }
        return [
            {**items[job_id], "semantic_score": scores[job_id]}
            for job_id in ranked_ids
            if job_id in items
        ]

    async def document_embeddings(
        self,
        keys: list[tuple[str, str]],
        embedding_config: EmbeddingConfig,
    ) -> dict[tuple[str, str], list[float]]:
        """Indexed embeddings (first chunk) of the given ``(source, source_job_id)`` jobs."""

        wanted = list(dict.fromkeys((str(s), str(j)) for s, j in keys if s and j))
        if not wanted or not await self.available():
            return {}
        expected_bytes = embedding_config.dimensions * 4
        out: dict[tuple[str, str], list[float]] = {}
        for source in sorted({s for s, _ in wanted}):
            ids = [j for s, j in wanted if s == source]
            clause, params = in_clause(ids)

            def _read(
                conn: sqlite3.Connection,
                source: str = source,
                clause: str = clause,
                params: list[Any] = params,
            ) -> list[dict[str, Any]]:
                return conn.execute(
                    f"""SELECT d.source_job_id, e.embedding
                    FROM recommendation_chunk_embeddings e
                    JOIN recommendation_chunks c ON c.id = e.chunk_id
                    JOIN recommendation_documents d ON d.id = c.document_id
                    WHERE e.provider = ? AND e.model = ? AND e.dimensions = ?
                      AND c.chunk_index = 0
                      AND d.source = ? AND d.source_job_id IN {clause};""",
                    [
                        embedding_config.provider,
                        embedding_config.model,
                        embedding_config.dimensions,
                        source,
                        *params,
                    ],
                ).fetchall()

            for row in await self.store.read(_read):
                blob = row["embedding"]
                if isinstance(blob, (bytes, bytearray, memoryview)) and (
                    len(blob) == expected_bytes
                ):
                    vector = np.frombuffer(bytes(blob), dtype="<f4").astype(np.float32)
                    out[(source, str(row["source_job_id"]))] = vector.tolist()
        return out

    async def _lexical_source(
        self,
        *,
        source: str,
        query_text: str,
        skills: list[str],
        filters: RecommendationFilters | None,
    ) -> list[dict[str, Any]]:
        normalized_skills = sorted({normalize_tag(skill) for skill in skills if skill})
        phrases: list[str] = []
        target_line = next(
            (line for line in query_text.splitlines() if line.startswith("Target roles:")),
            "",
        )
        raw_phrases = [*skills[:40], *target_line.removeprefix("Target roles:").split(",")]
        for value in raw_phrases:
            cleaned = re.sub(r"[^\w#+. -]+", " ", value.lower()).strip()
            if cleaned and cleaned not in phrases:
                phrases.append(cleaned)
        raw_search = " OR ".join(f'"{phrase}"' if " " in phrase else phrase for phrase in phrases)
        fts_query = build_fts5_query(raw_search, default_operator="OR") if raw_search else ""
        if not fts_query and not normalized_skills:
            return []

        filter_sql, filter_parameters = _document_filter_sql("d", filters)

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            scores: dict[str, tuple[float, str]] = {}

            if fts_query:
                fts_rows = conn.execute(
                    f"""SELECT d.source_job_id,
                               (-bm25(recommendation_documents_fts, 10.0, 5.0, 1.0)) AS fts_score,
                               d.indexed_at
                    FROM recommendation_documents_fts
                    JOIN recommendation_documents d ON d.id = recommendation_documents_fts.rowid
                    WHERE recommendation_documents_fts MATCH ?
                      AND d.source = ?
                      {filter_sql}
                    ORDER BY fts_score DESC, d.indexed_at DESC
                    LIMIT ?;""",
                    [fts_query, source, *filter_parameters, LEXICAL_LIMIT],
                ).fetchall()
                for row in fts_rows:
                    scores[row["source_job_id"]] = (
                        float(row["fts_score"] or 0.0),
                        str(row["indexed_at"] or ""),
                    )

            if normalized_skills:
                clause, skill_params = in_clause(normalized_skills)
                skill_rows = conn.execute(
                    f"""SELECT DISTINCT d.source_job_id, d.indexed_at
                    FROM recommendation_documents d
                    JOIN recommendation_document_skills ds ON ds.document_id = d.id
                    WHERE d.source = ?
                      AND ds.skill IN {clause}
                      {filter_sql}
                    ORDER BY d.indexed_at DESC
                    LIMIT ?;""",
                    [source, *skill_params, *filter_parameters, LEXICAL_LIMIT],
                ).fetchall()
                for row in skill_rows:
                    jid = row["source_job_id"]
                    prev_score, prev_ts = scores.get(jid, (0.0, str(row["indexed_at"] or "")))
                    scores[jid] = (prev_score + 1.0, prev_ts)

            ranked = sorted(
                scores.items(),
                key=lambda item: (item[1][0], item[1][1]),
                reverse=True,
            )[:LEXICAL_LIMIT]
            return [{"source_job_id": jid, "score": score} for jid, (score, _) in ranked]

        return await self.store.read(_read)

    async def _semantic_source(
        self,
        source: str,
        query_embedding: list[float],
        config: EmbeddingConfig,
        *,
        filters: RecommendationFilters | None,
    ) -> list[dict[str, Any]]:
        corpus_ver = await self.corpus_version()
        filter_sql, filter_parameters = _document_filter_sql("d", filters)

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            allowed_doc_ids: set[int] | None = None
            if filter_sql:
                rows = conn.execute(
                    f"""SELECT d.id FROM recommendation_documents d
                    WHERE d.source = ? {filter_sql};""",
                    [source, *filter_parameters],
                ).fetchall()
                allowed_doc_ids = {int(row["id"]) for row in rows}
                if not allowed_doc_ids:
                    return []
            return vector_matrix_cache.search_sync(
                conn,
                source=source,
                config=config,
                corpus_version=corpus_ver,
                query_embedding=query_embedding,
                allowed_doc_ids=allowed_doc_ids,
                limit=LEXICAL_LIMIT,
            )

        return await self.store.read(_read)

    async def _load_public_details(self, ranked_ids: list[str]) -> list[dict[str, Any]]:
        clause, params = in_clause(ranked_ids)
        sql = f"""
            SELECT {JOB_SELECT},
                   substr(j.description, 1, 3000) AS description_excerpt,
                   (
                       SELECT coalesce(js.direct_url, js.source_url)
                       FROM job_sources js WHERE js.job_id = j.id
                       ORDER BY js.id LIMIT 1
                   ) AS application_url
            FROM jobs j
            WHERE j.job_id IN {clause};
        """
        return await self.store.read(lambda conn: conn.execute(sql, params).fetchall())


def _waterloo_document_item(row: Any) -> dict[str, Any]:
    """A WaterlooWorks recommendation document in the ``list_jobs`` item shape."""

    metadata = loads_json(row["metadata"], {}) or {}
    return {
        "source_job_id": row["source_job_id"],
        "title": row["title"],
        "organization": metadata.get("company"),
        "division": metadata.get("division") or row["role_family"],
        "location_text": metadata.get("location"),
        "work_mode": metadata.get("work_mode"),
        "opportunity_type": metadata.get("opportunity_type"),
        "date_posted": metadata.get("date_posted"),
        "application_deadline": metadata.get("application_deadline"),
        "application_deadline_date": metadata.get("application_deadline_date"),
        "application_url": metadata.get("application_url"),
        "boards": metadata.get("boards") or [],
        "description": row["document_text"][:3000],
        "skill_tags": loads_json(row["normalized_skills"], []) or [],
        "requirement_tags": loads_json(row["requirement_tags"], []) or [],
    }


def _document_filter_sql(
    alias: str, filters: RecommendationFilters | None
) -> tuple[str, list[Any]]:
    """Build fixed-column SQL predicates; all user values remain parameters."""

    if filters is None:
        return "", []
    predicates: list[str] = []
    parameters: list[Any] = []
    if filters.target_roles:
        role_clauses = [f"lower({alias}.title) LIKE ?" for _ in filters.target_roles]
        predicates.append("(" + " OR ".join(role_clauses) + ")")
        parameters.extend(f"%{value.lower()}%" for value in filters.target_roles)
    if filters.locations:
        loc_clauses = [
            f"lower(coalesce(json_extract({alias}.metadata, '$.location'), '')) LIKE ?"
            for _ in filters.locations
        ]
        predicates.append("(" + " OR ".join(loc_clauses) + ")")
        parameters.extend(f"%{value.lower()}%" for value in filters.locations)
    if filters.work_modes:
        clause, params = in_clause([value.lower() for value in filters.work_modes])
        predicates.append(
            f"lower(coalesce(json_extract({alias}.metadata, '$.work_mode'), '')) IN {clause}"
        )
        parameters.extend(params)
    if filters.opportunity_types:
        clause, params = in_clause([value.lower() for value in filters.opportunity_types])
        predicates.append(
            f"lower(coalesce(json_extract({alias}.metadata, '$.opportunity_type'), '')) IN {clause}"
        )
        parameters.extend(params)
    if not predicates:
        return "", []
    return "AND " + " AND ".join(predicates), parameters


def _ranked_ids_with_lexical_floor(
    *,
    lexical: list[dict[str, Any]],
    fused: dict[str, float],
    excluded: set[str],
    limit: int,
) -> list[str]:
    """Keep strong exact recall while semantic retrieval broadens the candidate set."""

    lexical_available = sum(row["source_job_id"] not in excluded for row in lexical)
    floor_count = min(lexical_available, max(1, round(limit * LEXICAL_FLOOR_RATIO)))
    ranked: list[str] = []
    seen = set(excluded)
    for row in lexical:
        job_id = row["source_job_id"]
        if job_id not in seen:
            ranked.append(job_id)
            seen.add(job_id)
        if len(ranked) >= floor_count:
            break
    for job_id, _ in sorted(fused.items(), key=lambda item: item[1], reverse=True):
        if job_id in seen:
            continue
        ranked.append(job_id)
        seen.add(job_id)
        if len(ranked) >= limit:
            break
    return ranked[:limit]
