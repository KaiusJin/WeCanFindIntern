# feedback

Learns what the user likes from what they do, and keeps their explicit preferences.

## Signals

- The UI posts interaction events: views, saves, applies, more/less-like feedback.
- Tracker changes (`tracker.*` domain events, bulk changes included) become
  apply, interview, offer and rejection events.
- Each event stores a feature snapshot of the job: company, role family,
  location, work mode, term (`domain/features.py`).

## Learning (`domain/learner.py`)

- **Affinity** per feature value, newer events weigh more, shrunk toward 0 when
  evidence is thin.
- **Competitiveness** — interview rate per role family. After 5 or more
  applications with under 15% interviews, that family's roles drop one band
  (safe → match → reach) in scoped ranking.
- **Taste vector** — `rocchio_adjust` moves a query embedding toward liked and
  away from disliked jobs. ScopedRecommend recall (`agent/workflows/recall.py`)
  applies it to the Wiki query vector when an embedding provider is set: saves,
  applies and more-like are positives; unsaves, less-like and dismisses are
  negatives (net per job, 30-day half-life). It needs 3 or more liked jobs that
  are in the recommendations index; otherwise the Wiki vector is used as is.
- **Overrides** — the user can pin a value (affinity 1), ban it (removed from
  recommendations) or reset what was learned.

`recompute_model()` saves a versioned `feedback_models` row; the last 5 are kept.

## Model (`user.sqlite3`)

`interaction_events`, `recommendation_requests`, `career_preferences`,
`feedback_overrides`, `feedback_models`.

## Routes (`/api/v1/feedback`)

| Route | Purpose |
|---|---|
| `POST /events` | Batch of interaction events |
| `GET/PUT /preferences` | Explicit preferences (hard or soft) |
| `GET /insights` | What was learned and why |
| `PUT/DELETE /overrides` | Pin, ban or reset a learned value; remove an override |

`scripts/dev/evaluate_feedback_ranker.py` replays history to measure ranking quality.
