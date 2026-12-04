# Findings

Open issues found while reviewing the cloud collector's location handling.
They are recorded here and not fixed yet.

## Merging a duplicate splices locations field by field

**Where:** `refresh_canonical_fields()` in `cloud/storage/jobs.py`.

**What happens.** When an incoming posting is merged into an existing job
(`DedupeAction.MERGE`), `city`, `region_code` and `country_code` are each
filled only if that column is still empty. `location_text` and
`location_normalized` are not part of that loop: `location_normalized` is
filled only when it is `""`, and `location_text` never changes.

**When it triggers.** Three of the four merge rules do not require similar
locations: the same direct URL, the same description hash, or near-identical
content can merge postings whose stored locations differ.

**Examples.**

| Stored job | Merged posting | Result |
|---|---|---|
| Remote (all columns empty, `normalized = "remote"`) | Toronto, ON, CA | `city = Toronto`, `region_code = ON`, `country_code = CA`, but `location_text = "Remote"` and `location_normalized = "remote"` |
| `region_code = WA`, `country_code = US`, no city | Vancouver, BC, CA | `city = Vancouver` is added to Washington: "Vancouver, WA, US" |
| `country_code = US` only ("United States") | Austin, TX, US | `city`, `region_code` become Austin, TX; `location_text` stays "United States" |

The published feed exports all five columns, so the desktop app can show one
place and filter by another.

**Suggested fix.** Treat the location as one value. On merge, keep the more
specific complete location (city over region over country over Remote) and
write `city`, `region_code`, `country_code`, `location_text` and
`location_normalized` together.

## A changed source overwrites the job's location with its own

**Where:** the `source is not None` branch of the ingest loop in
`cloud/storage/jobs.py`.

When a source that is already attached to a job sends a changed payload, every
column in `SOURCE_OWNED_JOB_FIELDS`, the location columns included, is
replaced by that source's values. A job merged from several sources therefore
shows the location of whichever source changed last, which may be less
specific than what another source gave.

## Workday jobs bypass `cloud.location`

**Where:** `read_jobs()` in `cloud/parallel.py` loads the Workday
`jobs.jsonl.gz` fetched from CSC as finished `NormalizedJob` records.

Their `location` was parsed by the CSC pipeline, so Workday jobs do not follow
the collector's rules (Remote without a country, a written state as a hard
constraint, and so on). Deferred while the Workday pipeline is being changed.
