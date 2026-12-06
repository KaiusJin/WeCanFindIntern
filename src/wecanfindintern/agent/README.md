# agent

The AI Assistant. It reads and changes the workspace through tools.

## A turn

1. **Context** — memory builds the prompt context (`memory/`).
2. **Plan** — clear requests go through fast rules (`planner/fast_path.py`);
   others go to the LLM planner. The plan is a list of tool calls.
3. **Run** — read tools and routine Tracker writes run right away. Removing
   Tracker records and replacing the profile create an approval with an exact
   preview; they run only after the user approves.
4. **Reply** — reports are formatted deterministically or written by the LLM
   (`presenter/`). Everything streams over SSE.

Messages can attach up to five jobs.

## Tools (`catalog.py`, `tools/`)

Search jobs, job details, analyse a job, compare 2–5 jobs, recommend jobs,
read profile, propose profile update, list Tracker, add to Tracker, update
stage, remove from Tracker (approval), update profile (approval), generate
interview questions.

## Memory (`memory/`)

- Sliding window of recent messages within a token budget.
- Rolling summary of older turns.
- Long-term memories extracted from conversations, recalled by relevance and recency.
- Explicit preferences, which override inferred memories.

Limits come from `AGENT_MEMORY_*` environment variables (`memory/config.py`).

## Routes (`/api/v1/agent`)

Sessions (create, list, delete), messages, tool calls, streamed messages,
approvals and decisions, session memory, deleting a memory, and the embedding config.
