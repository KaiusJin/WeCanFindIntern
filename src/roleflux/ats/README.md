# ats

Resume checks with transparent, rule-based scores. AI commentary is optional.

| Route | Purpose |
|---|---|
| `POST /api/v1/resumes/extract-pdf` | Extract text from a PDF and score parsing readiness |
| `POST /api/v1/ats/score` | Parsing-readiness score by category, with evidence |
| `POST /api/v1/ats/score/commentary` | LLM commentary on that score |
| `POST /api/v1/ats/match` | Resume-to-job match: requirements met, gaps, eligibility |
| `POST /api/v1/ats/match/commentary` | LLM commentary on that match |

- `parsing_readiness.py` — text extraction, section recognition, contact parsing,
  entry structure, reading order, date consistency.
- `match_scoring.py` — skill and requirement matching with evidence lines.
- `commentary.py`, `prompts.py` — commentary grounded in the computed result.
