# Common development commands. Run `make help` to list them.
PYTHON ?= python3
export PYTHONPATH := src

.DEFAULT_GOAL := help
.PHONY: help install-dev run test coverage simulate lint format typecheck check

help:  ## List the available commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-12s %s\n", $$1, $$2}'

install-dev:  ## Install the pinned development tools
	$(PYTHON) -m pip install --requirement requirements-dev.txt

run:  ## Take today's snapshot
	$(PYTHON) -m breakout_radar

test:  ## Run the test suite
	$(PYTHON) -m unittest discover --start-directory tests --top-level-directory .

coverage:  ## Run the tests and report coverage
	$(PYTHON) -m coverage run -m unittest discover --start-directory tests --top-level-directory .
	$(PYTHON) -m coverage report

simulate:  ## Replay the scheduled workflow in a controlled environment
	$(PYTHON) -m tests.simulate_workflow

lint:  ## Lint and check formatting
	ruff check .
	ruff format --check .

format:  ## Format the code and apply safe lint fixes
	ruff format .
	ruff check --fix .

typecheck:  ## Type-check the source and tests
	mypy

check: lint typecheck coverage simulate  ## Run every check that CI runs
