# waterlooworks

WaterlooWorks access through a dedicated local Chrome window, plus a local job library.

## Flow

1. **Connect** — launch Chrome with its own profile. The user signs in (SSO/MFA)
   in that window. The backend controls it over CDP.
2. **Collect** — read each of the five boards through the site's own
   authenticated APIs and store postings. Each board reports its own progress.
3. **Browse** — search and filter stored postings (FTS5, fuzzy, optional semantic).
4. **Sync applications** — read "Total Submitted" and update matching Tracker records.

## Routes

| Route | Purpose |
|---|---|
| `GET /api/v1/waterlooworks/status` | Connection and collection status |
| `POST /api/v1/waterlooworks/launch` | Open the Chrome window |
| `POST /api/v1/waterlooworks/collect` | Start collection |
| `POST /api/v1/waterlooworks/applications/sync` | Import submitted applications |
| `GET /api/v1/waterlooworks/jobs` | List stored jobs |
| `GET /api/v1/waterlooworks/jobs/{source_job_id}` | Job detail |
| `GET/PUT/DELETE /api/v1/tracker/bookmarks/waterlooworks[/{id}]` | Bookmarks |

## Layout

- `domain/` — boards and their opportunity types, dates, posting and salary rules.
- `features/` — one folder per use case (connection, collect_jobs, browse_jobs, sync_applications).
- `infrastructure/browser/` — Chrome session and in-page extraction scripts.
- `infrastructure/persistence/` — SQLite schema and repositories.
- `integrations/` — adapters other packages use (catalog indexer, tracker).

## Settings

| Variable | Default |
|---|---|
| `WATERLOOWORKS_DB_PATH` | `~/.wecanfindintern/waterlooworks.sqlite3` |
| `WATERLOOWORKS_CHROME_PROFILE` | `~/.wecanfindintern/chrome-waterlooworks` |
| `WATERLOOWORKS_CHROME_BINARY` | system Chrome |
| `WATERLOOWORKS_URL` | WaterlooWorks home |
