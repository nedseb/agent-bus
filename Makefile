.DEFAULT_GOAL := help
PYTHON ?= python3
VENV := .venv/bin

.PHONY: help setup lint lint-code lint-format lint-types lint-shell lint-workflows lint-specs format test test-bus test-page ci

help: ## Show the available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 12

setup: ## Install the development tools and the git hooks
	$(PYTHON) -m venv .venv
	$(VENV)/pip install --quiet -r requirements-dev.txt
	npm ci

lint: lint-code lint-format lint-types lint-shell lint-workflows lint-specs ## Run all the static checks (add -k to see every failure)

lint-code:
	$(VENV)/ruff check .

lint-format:
	$(VENV)/ruff format --check .

lint-types:
	$(VENV)/mypy

lint-shell:
	shellcheck install.sh scripts/*.sh .husky/commit-msg .husky/pre-commit

lint-workflows:
	$(VENV)/actionlint

lint-specs:
	OPENSPEC_TELEMETRY=0 node_modules/.bin/openspec validate --all --strict --no-interactive

format: ## Fix lint findings and format the code
	$(VENV)/ruff check --fix .
	$(VENV)/ruff format .

test: test-bus test-page ## Run the test suite

test-bus:
	$(PYTHON) -m unittest discover -s tests

test-page: ## Run the tests of the web page (Node.js)
	node --test tests/web/*.test.mjs

ci: lint test ## Run everything the CI runs on the code
