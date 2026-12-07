# agent

The AI Assistant. It runs each user message as a background turn, calls actions on
the workspace, and drives long LangGraph workflows that pause for the user.

## A turn (`conversation/`, `runtime/manager.py`)

1. **Start** — `POST /sessions/{id}/messages` starts a background turn and returns
   its id at once. One turn runs per session (a second one gets 409).
2. **Answer a pause** — if a workflow in the session is waiting, the message is
   parsed as the answer (`answers.py`) and the workflow resumes.
3. **Route** — clear requests match deterministic rules; others get a structured
   LLM plan of up to 4 actions per round, at most 3 rounds (`router.py`).
4. **Run** — read actions return cards. Writes that need approval, and every
   long flow, start a workflow instead (`actions.py`).
5. **Reply** — deterministic when possible, else a streamed LLM answer (`reply.py`).

Every event is saved with a sequence number. `GET /turns/{id}/events?after=seq`
replays and then follows the stream, so a reload or reconnect loses nothing.

## Runtime (`runtime/`)

| Module | Role |
|---|---|
| `manager.py` | Background turns, persisted events, replay, cancel |
| `driver.py` | Start, resume and cancel LangGraph workflows; forward their events |
| `checkpoint.py` | `AsyncSqliteSaver` in its own file, `checkpoints.sqlite3` |
| `interrupts.py` | Typed pauses: `questions`, `approval`, `choice`, `scope`, `feedback` |
| `events.py` | Event protocol: text deltas, cards, steps, progress, interrupts, done |
| `context.py` | Per-run context (services, LLM tiers, language); never checkpointed |
| `llm.py` | Structured calls: JSON → Pydantic with one repair attempt |

Two model tiers: **fast** (routing, extraction) and **deep** (drafting, planning).
Requests carry the fast model and optional `deep_*` fields; without them the
fast model does both.

## Actions (`conversation/actions.py`, `tools/`)

Search jobs, job details, deep analysis, compare 2–5 jobs, recommend jobs,
interview questions, read Profile, list Tracker, add to Tracker, change stage.
Removing Tracker records and replacing the Profile run through `confirm_action`.
Wiki, gap, check-in and scoped recommendations start their workflows.

## Workflows (`workflows/`)

| Workflow | Does |
|---|---|
| `confirm_action` | Shows an exact preview, runs the write only after approval |
| `wiki_build` | Extract claims → ask follow-ups → draft pages → approve per page → sync skills to Profile |
| `gap_plan` | Target job or role → requirement matrix → gaps and readiness → weekly plan → approve |
| `plan_checkin` | Weekly progress summary → reflection → replan remaining weeks → approve |
| `scoped_recommend` | Confirm hard scope → rank v5 → more/less-like feedback, several rounds |

`recall.py` gives every workflow one candidate shape from the public catalog and
WaterlooWorks. Workflows survive restarts: a paused one resumes from its checkpoint.
Finished workflows are pruned.

## Memory (`memory/`)

Sliding window of recent messages within a token budget, plus a rolling summary.
Facts the user states about themselves go to the Knowledge Wiki inbox for review.
Limits come from `AGENT_MEMORY_*` environment variables (`memory/config.py`).

## Routes (`/api/v1/agent`)

| Route | Purpose |
|---|---|
| `POST/GET /sessions`, `DELETE /sessions/{id}` | Sessions |
| `GET /sessions/{id}/messages`, `/workflows`, `/turn` | History, workflows, the running turn |
| `POST /sessions/{id}/messages` | Start a turn |
| `GET /turns/{id}/events`, `POST /turns/{id}/cancel` | Event stream (SSE), stop |
| `POST /workflows/start/{name}` | Start a workflow from a page (Knowledge, Growth) |
| `POST /workflows/{id}/resume`, `/cancel` | Answer a pause, cancel |
| `PUT /embedding-config` | Embedding provider at runtime |
