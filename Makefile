PYTHON ?= .venv/bin/python
RUFF ?= .venv/bin/ruff
NODE ?= node

.PHONY: check lint boundaries test test-db contract frontend-check format-check

check: lint boundaries test test-db contract frontend-check

lint:
	$(RUFF) check src tests scripts desktop/build

boundaries:
	PYTHONPATH=src $(PYTHON) scripts/dev/check_backend_boundaries.py

test:
	PYTHONPATH=src $(PYTHON) -m pytest -m "not db"

test-db:
	PYTHONPATH=src $(PYTHON) -m pytest tests/integration -m db

contract:
	PYTHONPATH=src $(PYTHON) scripts/dev/verify_frontend_api_contract.py

frontend-check:
	npm --prefix frontend run check
	@set -e; for f in desktop/src/*.js desktop/forge.config.js; do $(NODE) --check "$$f"; done
	$(NODE) --test desktop/tests/*.test.mjs

format-check:
	$(RUFF) format --check src tests scripts desktop/build
