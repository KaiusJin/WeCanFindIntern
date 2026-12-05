# Database schema

This project is in development and stores only the final database definitions.
There is no numbered migration chain or migration tracking table. When the
schema changes, recreate development databases from these definitions.

## Desktop / local API

`database/schema.sql` creates the full desktop schema, indexes, constraints,
functions, triggers, and initial singleton rows. Requires PostgreSQL 16+ with
`pgcrypto`, `pg_trgm`, and `vector` available.

```bash
PYTHONPATH=src .venv/bin/python scripts/maintenance/init_db.py
```

The desktop bundles this file and initializes an empty database on first launch.
Subsequent launches skip initialization when `public.jobs` already exists; this
is not an upgrade mechanism. To apply SQL manually to an empty database:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 --single-transaction -f database/schema.sql
```

## Public job feed

Public jobs are collected and published by the separate `intern-ingestion-pipeline`
repository. The desktop never connects to the cloud database: it downloads the
published feed packages and mirrors them into `public.jobs` and `public.job_sources`.
The columns it receives are the allowlists in `src/wecanfindintern/job_feed.py`.
A job removed from the feed is deleted locally; tracker entries keep their own copy.
Desktop Profile, Tracker, Agent, and recommendation tables stay local.
