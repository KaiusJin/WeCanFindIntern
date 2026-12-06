# recommendations

Job recommendations, semantic search, and deep job analysis.

## Index

- `indexer.py` builds one retrieval document per job (public and WaterlooWorks)
  in `catalog.sqlite3`. It works in small batches and only redoes changed jobs.
- When an embedding provider is set, it stores embeddings as BLOBs.
- `vector_cache.py` keeps embeddings in a NumPy matrix in memory until the corpus changes.

## Recommend

1. Build a query from the profile and preferences (`documents.py`).
2. Recall candidates by full-text and, when available, vector similarity.
   If that finds nothing, fall back to skill search, then to recent jobs.
3. Score each job on skills, title, requirements, description, semantic
   similarity, role/location/work-mode preferences, career level, freshness,
   and deadline (`scoring.py`). The score is relative fit, not a chance of an offer.
4. Optionally let an LLM adjust the top results within fixed limits (`rerank.py`).
5. Cache results for a short time (`cache.py`).

Tracked jobs are excluded on request.

## Other services

- `semantic_search.py` — embedding search used by `semantic=true` on job lists.
- `job_analysis.py` — evidence-based analysis of one full job description against the profile.

## Embedding settings

`RECOMMEND_EMBEDDING_PROVIDER`, `RECOMMEND_EMBEDDING_MODEL`,
`RECOMMEND_EMBEDDING_API_BASE`, `RECOMMEND_EMBEDDING_API_KEY`,
`RECOMMEND_EMBEDDING_DIMENSIONS`. The UI can also set them at runtime.
