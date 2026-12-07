# recommendations

Job recommendations, semantic search, and deep job analysis.

## Index

- `indexer.py` builds one retrieval document per job (public and WaterlooWorks)
  in `catalog.sqlite3`. It works in small batches and only redoes changed jobs.
- When an embedding provider is set, it stores embeddings as BLOBs.
- `vector_cache.py` keeps embeddings in a NumPy matrix in memory until the corpus changes.

## Recommend (`service.py`, ranker `recommend.v5`)

1. Build a query from the profile and preferences (`documents.py`).
2. Recall candidates by full-text and, when available, vector similarity.
   If that finds nothing, fall back to skill search, then to recent jobs.
3. Score each job on skills, title, requirements, description, semantic
   similarity, role/location/work-mode preferences, career level, freshness,
   and deadline (`scoring.py`). Skills are the Profile skills plus the Knowledge
   Wiki skill graph. The score is relative fit, not a chance of an offer.
4. Add learned points from the feedback model: 15 × mean affinity of the job's
   features, between −15 and 15. Banned companies or roles are dropped.
5. Optionally let an LLM adjust the top results within fixed limits (`rerank.py`).
6. Cache results for a short time (`cache.py`); the key includes the Wiki skills
   and the feedback model version.

Tracked jobs are excluded on request. Each Assistant recommendation is logged
in `recommendation_requests` so later feedback can be tied to it.

## Scoped recommendations (`scoped.py`)

Used by the `scoped_recommend` Agent workflow.

- `SearchScope` holds hard limits (sources, role families, title keywords,
  locations, work modes, opportunity types, terms, excluded companies, posting age). No result ever breaks them.
- `rank_candidates_v5` = base score + learned points + soft-preference bonus +
  reach/match/safe adjustment from competitiveness.
- At most 2 jobs per company; 20% of slots go to exploration (features with
  little evidence); reach roles are capped.

## Other services

- `semantic_search.py` — embedding search used by `semantic=true` on job lists.
- `job_analysis.py` — evidence-based analysis of one full job description against the profile.

## Embedding settings

`RECOMMEND_EMBEDDING_PROVIDER`, `RECOMMEND_EMBEDDING_MODEL`,
`RECOMMEND_EMBEDDING_API_BASE`, `RECOMMEND_EMBEDDING_API_KEY`,
`RECOMMEND_EMBEDDING_DIMENSIONS`. The UI can also set them at runtime.
