PYTHON ?= python3.13

.PHONY: setup test check demo serve
setup:
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install -r requirements.lock
	.venv/bin/python -m pip install -e '.[dev]'
test:
	.venv/bin/pytest -q
check:
	.venv/bin/ruff check src tests scripts
	.venv/bin/ruff format --check src tests scripts
	node --check src/not_strava/static/app.js
demo:
	.venv/bin/not-strava --data-dir data/demo demo
serve:
	.venv/bin/not-strava --data-dir data/demo serve
