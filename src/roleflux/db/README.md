# db

Local storage in two SQLite files.

| Store | File | Holds |
|---|---|---|
| user | `user.sqlite3` | Profile, resumes, tracker, interview history, agent sessions and memory |
| catalog | `catalog.sqlite3` | Public jobs, full-text index, recommendation documents and embeddings, LLM cache |

## Pieces

- `pool.py` — `Database` opens both stores and applies `schemas/*.sql`.
- `sqlite.py` — `SqliteStore`: WAL mode, a pool of read connections, and one
  writer queue with priorities. Also checkpoints and online backups.
- `helpers.py` — date/UUID/JSON conversion, `IN (...)` builder, FTS5 query
  builders (prefix and fuzzy match from the index vocabulary), and paging for
  semantic results.
- `schemas/` — the full schema for each store. Tables are created with
  `IF NOT EXISTS`, so startup is safe to repeat.

WaterlooWorks keeps its own SQLite file; see `waterlooworks/README.md`.
