# domain

Pure job rules shared by every job source. No I/O.

- `classification.py`, `classification_rules.py` — opportunity type
  (internship, co-op, new grad, …), schedule, job category, skill and
  requirement tags, from title and description keywords.
- `location.py` — turns free-text locations into city / region / country using
  pycountry, geonamescache, and fuzzy matching. Also detects work mode.
- `salary.py` — finds salary ranges and pay intervals in descriptions.
- `normalization.py` — text, company name, and employment type cleanup.
- `job_snapshot.py` — read-only job snapshot passed between catalog and tracker.
