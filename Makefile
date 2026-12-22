# Common development commands. Run `make help` to list them.
# Every command creates .venv on first use, so no global installs are needed.
VENV ?= .venv
PYTHON := $(VENV)/bin/python
export PYTHONPATH := src

.DEFAULT_GOAL := help
.PHONY: help setup run rebuild doctor test coverage simulate lint format typecheck check clean

help:  ## List the available commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-10s %s\n", $$1, $$2}'

$(PYTHON):
	@bash scripts/bootstrap.sh $(VENV)

setup: $(PYTHON)  ## Create .venv with Python 3.11+ and the pinned tools
	@$(PYTHON) --version

run: $(PYTHON)  ## Take today's snapshot and publish the radar
	$(PYTHON) -m breakout_radar run

rebuild: $(PYTHON)  ## Rebuild the tables and the radar from saved data, offline
	$(PYTHON) -m breakout_radar rebuild

doctor: $(PYTHON)  ## Check this machine and Apple's live endpoints in seconds
	$(PYTHON) -m breakout_radar doctor

test: $(PYTHON)  ## Run the test suite
	$(PYTHON) -m unittest discover --start-directory tests --top-level-directory .

coverage: $(PYTHON)  ## Run the tests and report coverage
	$(PYTHON) -m coverage run -m unittest discover --start-directory tests --top-level-directory .
	$(PYTHON) -m coverage report

simulate: $(PYTHON)  ## Replay the scheduled workflow in a controlled environment
	$(PYTHON) -m tests.simulate_workflow

lint: $(PYTHON)  ## Lint and check formatting
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

format: $(PYTHON)  ## Format the code and apply safe lint fixes
	$(PYTHON) -m ruff format .
	$(PYTHON) -m ruff check --fix .

typecheck: $(PYTHON)  ## Type-check the source and tests
	$(PYTHON) -m mypy

check: lint typecheck coverage simulate  ## Run every check that CI runs

clean:  ## Remove the virtual environment and tool caches
	rm -rf $(VENV) .mypy_cache .ruff_cache .coverage htmlcov
