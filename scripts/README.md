# Scripts

| Script | Purpose |
|---|---|
| `dev/check_backend_boundaries.py` | Enforce backend package boundaries (CI) |
| `dev/verify_frontend_api_contract.py` | Check frontend API paths against OpenAPI (CI) |
| `dev/verify_data_api_contract.py` | Check the public job API response shape |
| `dev/evaluate_agent_job_tools.py` | Run Assistant job tools against local data |
| `dev/probe_recommendation_quality.py` | Print recommendations for a sample profile |
| `maintenance/init_db.py` | Create both databases |
| `maintenance/backfill_recommendation_index.py` | Rebuild the recommendation index |

Run from the repository root with `PYTHONPATH=src .venv/bin/python <script>`.
