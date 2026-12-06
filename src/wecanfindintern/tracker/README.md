# tracker

The application pipeline in `user.sqlite3`.

- Records come from public jobs, WaterlooWorks jobs, or custom entries.
- Stages: `interested` → `applied` → `interview` → `offer` / `rejected`.
  Each stage change sets its date and adds a timeline event.
- Each record keeps a snapshot of the job so it stays readable after the job leaves the library.
- WaterlooWorks records also keep the stage reported by WaterlooWorks.

## Routes (`/api/v1/tracker`)

| Route | Purpose |
|---|---|
| `GET /contract` | Stage and source vocabulary for the UI |
| `GET /`, `POST /` | List with filters, create |
| `GET/PATCH/DELETE /{id}` | Read, update, delete one record |
| `PATCH /bulk`, `DELETE /bulk` | Bulk update or delete |
| `GET /{id}/events` | Timeline |
| `GET/PUT/DELETE /bookmarks[/{job_id}]` | Public job bookmarks |
| `GET /export.csv` | CSV export |

## Layout

- `domain/rules.py` — stage rules and invariants.
- `features/` — one folder per route group.
- `infrastructure/` — separate read and write repositories behind `TrackerRepository`.
