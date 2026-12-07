# api

Builds the FastAPI app.

## What `create_app` does

- Opens both SQLite stores and points the LLM cache at the catalog store.
- Creates shared services on `app.state`: catalog facade, agent memory,
  WaterlooWorks service, recommendation indexer, semantic search, scheduler.
- Registers background tasks:

| Task | Interval | Work |
|---|---|---|
| `recommendation_index` | 2 s while busy, else 30 s | Index changed public jobs, re-index WaterlooWorks jobs every 10th run, embed missing chunks |
| `public_job_sync` | `ROLEFLUX_JOB_SYNC_INTERVAL_SECONDS` (default 4 h, 5 min after an error) | Pull the public job feed (desktop only) |
| `llm_cache_purge` | 6 h | Delete expired LLM cache rows |
| `db_maintenance` | 30 min | WAL checkpoint both stores, evict idle vector caches |

- Mounts every feature router, then serves `frontend/dist` (or `ROLEFLUX_WEB_DIR`) at `/`.

## Own routes

| Route | Purpose |
|---|---|
| `GET /health` | Both databases answer |
| `GET /desktop/status` | Sync status and scheduler task status |
| `POST /desktop/sync/run` | Start a feed sync now |
| `POST /desktop/backup` | Write a consistent copy of `user.sqlite3` into the backups folder |

## Middleware

`middleware.py` adds security headers, cache headers for static files, and,
when a desktop token is set, rejects API requests without that token.
