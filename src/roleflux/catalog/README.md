# catalog

The public job library in `catalog.sqlite3`.

## Browse (`features/browse_jobs`)

| Route | Purpose |
|---|---|
| `GET /api/v1/jobs` | Filtered, cursor-paged job list |
| `GET /api/v1/jobs/facets` | Filter options with counts |
| `GET /api/v1/jobs/geo-distribution` | Job counts by country and region for the map |
| `GET /api/v1/jobs/{job_id}` | Full job with sources |

Search:

- Keyword search uses FTS5 over title, company, location, skills, and
  description, with English stemming and prefix match.
- When a query has no exact hits, terms are expanded to close words from the index (fuzzy).
- `semantic=true` ranks by embedding similarity (needs an embedding provider).
- `sort` = `newest`, `relevance`, or `salary_desc`.
- Location facets cascade: selected countries narrow regions, regions narrow cities.

Facet results are cached in memory and cleared after each sync.

## Sync (`features/sync_feed`)

The desktop app pulls a public feed published by the ingestion pipeline.

1. Read `manifest.json` over HTTPS.
2. Apply gzip deltas from the local version up to the latest; use the full
   snapshot when no delta fits or a delta is bad.
3. Check every package by SHA-256 before writing.
4. Write rows in batches; a row with `deleted: true` removes the job.

`package.py` lists the accepted job and source fields. It must match the
pipeline's field list. The sync runs on the scheduler and holds a file lock.

## Public interface

- `facade.py` — `CatalogFacade`, read-only job lookups for other packages.
- `api.py` — router export.
