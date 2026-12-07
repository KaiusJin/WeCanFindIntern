# Backend (`wecanfindintern`)

FastAPI service that powers the web UI and the desktop app. All data is local SQLite.

## Packages

| Package | Role |
|---|---|
| `api` | App factory, router wiring, background tasks, security middleware |
| `platform` | Settings, task scheduler, process lock, SSE helpers |
| `db` | Two SQLite stores (`user.sqlite3`, `catalog.sqlite3`) and their schemas |
| `llm` | One gateway for all chat providers, JSON parsing, response cache |
| `domain` | Shared job rules: classification, location, salary, text normalization |
| `catalog` | Public job library: browse/search API and feed sync |
| `waterlooworks` | WaterlooWorks sign-in, collection, local job library, application sync |
| `tracker` | Application pipeline, bookmarks, CSV export |
| `profile` | Candidate profile and resume import |
| `recommendations` | Job indexing, hybrid retrieval, scoring, semantic search, job analysis |
| `ats` | Resume parsing-readiness score and resume-to-job match |
| `cover_letter` | Cover letter generation and DOCX/PDF export |
| `interview` | Mock interview questions, answer analysis, local transcription, history |
| `knowledge` | Knowledge Wiki: reviewed facts, pages, skill graph |
| `growth` | Gap analysis, growth plans, daily tasks, weekly check-ins |
| `feedback` | Interaction events, explicit preferences, learned affinities |
| `agent` | AI Assistant: background turns, actions, LangGraph workflows, memory |
| `desktop` | Sidecar entry point used by Electron |

Each package has its own `README.md`.

## Boundaries

- Feature packages (`agent`, `ats`, `catalog`, `cover_letter`, `feedback`, `growth`,
  `interview`, `knowledge`, `profile`, `recommendations`, `tracker`, `waterlooworks`)
  talk to each other only through public modules such as `facade.py`, `integrations/`, or package exports.
- `db`, `llm`, and `platform` never import feature packages.
- `feedback` learns from Tracker through `tracker.*` events on the event bus,
  not by importing `tracker`.
- The package graph has no cycles.
- `scripts/dev/check_backend_boundaries.py` enforces these rules in CI.

## Run

```sh
PYTHONPATH=src .venv/bin/uvicorn wecanfindintern.api.app:app --reload
```

The app serves the API under `/api/v1` and the built frontend (`frontend/dist`) at `/`.
