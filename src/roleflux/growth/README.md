# growth

Gap analysis against target jobs and the growth plans that close the gaps.

## Model (`user.sqlite3`)

| Table | Holds |
|---|---|
| `gap_reports` | Target, requirement matrix, gaps, readiness |
| `growth_plans`, `plan_tasks` | Weekly plans and their tasks |
| `plan_checkins` | Weekly check-ins: summary, reflection, replan |

## Rules (`domain/`)

- `matrix.py` — combine requirements extracted from up to 20 sampled jobs into a
  matrix weighted by how often each appears; deterministic fallback extraction.
- `gaps.py` — score each requirement against the effective skills (Wiki + Profile)
  and compute readiness. No requirements means readiness 0.
- `planner.py` — validate a plan against weekly hours, trim it deterministically,
  and pick today's tasks.

The `gap_plan` and `plan_checkin` Agent workflows produce reports, plans and
check-ins. Completing a task with a note adds skill evidence to the Wiki inbox.

## Routes (`/api/v1/growth`)

| Route | Purpose |
|---|---|
| `GET /gap-reports[/{id}]` | Gap reports |
| `GET /plans[/{id}]` | Plans with weeks and tasks |
| `GET /today` | Today's tasks |
| `PATCH /tasks/{id}` | Update a task's status (`todo`, `doing`, `done`, `skipped`) and note |
| `GET /checkins` | Check-ins, including ones due |
