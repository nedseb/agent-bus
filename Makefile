.DEFAULT_GOAL := help
PYTHON ?= python3
VENV := .venv/bin

.PHONY: help setup lint format test ci

help: ## Show the available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 12

setup: ## Install the development tools and the git hooks
	$(PYTHON) -m venv .venv
	$(VENV)/pip install --quiet -r requirements-dev.txt
	npm ci

lint: ## Check formatting, lint, types and shell scripts
	$(VENV)/ruff check .
	$(VENV)/ruff format --check .
	$(VENV)/mypy
	shellcheck scripts/*.sh .husky/commit-msg .husky/pre-commit

format: ## Fix lint findings and format the code
	$(VENV)/ruff check --fix .
	$(VENV)/ruff format .

test: ## Run the test suite
	$(PYTHON) -m unittest discover -s tests

ci: lint test ## Run everything the CI runs on the code
