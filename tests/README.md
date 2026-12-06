# Test organization

Keep module-owned tests in a `tests/` directory next to the implementation.
Keep tests spanning multiple modules in the repository-level `tests/` directory.

| Location | Ownership |
|---|---|
| `src/wecanfindintern/<module>/tests/` | Python module behavior, including route and repository tests using fakes |
| `src/wecanfindintern/agent/memory/tests/` | Agent memory behavior |
| `src/wecanfindintern/recommendations/tests/` | Recommendation indexing, retrieval, and scoring behavior |
| `src/wecanfindintern/waterlooworks/tests/` | Local browser collection, SQLite storage, and application synchronization |
| `frontend/src/**/*.test.ts` | Web UI, stores, SSE/markdown parsers, and feature controllers |
| `desktop/tests/` | Electron runtime and packaging |
| `tests/integration/` | Cross-module flows and dual-SQLite integration |

Use `test_*.py` for Python tests, `*.test.ts` for frontend tests, and `*.test.mjs` for desktop tests. Keep fixtures
under the owning test directory's `fixtures/` subdirectory. Place shared pytest
fixtures in the nearest common ancestor's `conftest.py`.

Pytest recursively discovers tests under `src/wecanfindintern` and `tests`.
Importlib mode supports repeated test filenames across modules, and the
configured Python paths make application imports work without editing `sys.path`.
Module test directories do not need `__init__.py` files.
The root integration suite uses explicit packages for its shared helper imports.
Module tests and fixtures are excluded from the installed Python wheel.

Run from the repository root:

```sh
# All Python tests, or only unit tests without the integration suite
.venv/bin/python -m pytest
.venv/bin/python -m pytest -m "not db"

# One module, including tests in its nested modules
.venv/bin/python -m pytest src/wecanfindintern/agent

# Frontend and desktop checks
npm --prefix frontend run check
node --test desktop/tests/*.test.mjs
```

Database integration tests use the `db` marker and run against disposable
temporary dual-SQLite databases (`user.sqlite3` + `catalog.sqlite3`).

`make check` runs lint, backend boundary checks, Python unit tests, dual-SQLite
integration tests (`make test-db`), the frontend/API contract check, and
frontend/desktop checks. Override `PYTHON`, `RUFF`, or `NODE` to select other
installed tools.

CI is split into `static-checks.yml` (lint, boundaries, and API contract),
`backend-tests.yml`, `database-tests.yml`, and `frontend-tests.yml`. The
workflows run on PRs and pushes to `main` to avoid duplicate branch-push/PR
runs, and support manual runs on other branches. The Node runtime is explicitly
set to 24. All workflows use the Makefile entry points; Python discovery roots
remain configured in `pyproject.toml`.
