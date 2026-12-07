# knowledge

The Knowledge Wiki: what the app knows about the candidate, kept as reviewed
facts (claims) and readable pages. Other features read it through `public.py`.

## Model (`user.sqlite3`)

| Table | Holds |
|---|---|
| `knowledge_claims` | One fact each: kind, `subject_key` (e.g. `skill:python`), source, status (`pending` / `active` / `rejected` / `superseded`) |
| `knowledge_pages`, `knowledge_page_versions` | Markdown pages that cite claims, with every version |
| `knowledge_skills` | Skill graph materialized from active claims: level and evidence count |
| `knowledge_chunks` | Page chunks for retrieval |
| `knowledge_meta` | Build state and skipped follow-up questions |

## Rules (`domain/`)

- `reconcile.py` — merge new claims; a newer claim on the same subject supersedes
  the old one; conflicting claims are flagged for a follow-up question.
- `coverage.py` — check pages against templates and produce follow-up questions
  (English or Chinese).
- `profile_sync.py` — propose Profile changes (new skills) from active claims.
- `profile_skills.py` — merge resume Profile skills under the Wiki skill graph.
  Skills used in work or projects count as level 2; listed-only skills as level 1.

Building and updating the Wiki is the `wiki_build` Agent workflow. Facts stated in
conversation arrive as `pending` claims in the inbox.

## Facade (`public.py`)

`effective_skills(profile)`, `get_skill_graph`, `candidate_summary`,
`candidate_query_vector`, `search_wiki`, `add_claims`, `commit_pages`,
page and claim reads, `decide_claim`, and inbox extraction from messages.

## Routes (`/api/v1/knowledge`)

| Route | Purpose |
|---|---|
| `GET /pages`, `GET/PUT /pages/{slug}` | List, read, edit a page |
| `GET /pages/{slug}/versions` | Version history |
| `GET /claims`, `POST /claims/{id}/decision` | Inbox: accept or reject a fact |
| `GET /skills` | Skill graph |
