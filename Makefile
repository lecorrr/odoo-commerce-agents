.DEFAULT_GOAL := help
.PHONY: help install format check test test-db

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and
# pytest plugins ahead of the virtual environment's.
unexport PYTHONPATH
export TEST_DATABASE_URL ?= postgresql://test:test@127.0.0.1:5461/test

help:
	@echo "Change it"
	@echo "  install     install the packages of the lock file"
	@echo "  check       format, linter, types and tests; needs Docker for PostgreSQL"
	@echo "  format      format, and repair what the linter can"

install:
	uv sync --locked

format:
	uv run ruff format .
	uv run ruff check --fix .

test-db:
	@docker compose --profile test up --detach --wait --quiet-pull test-db

check: test-db
	uv run ruff format --check .
	uv run ruff check .
	uv run lint-imports
	uv run mypy
	uv run coverage run -m pytest
	uv run coverage report

test: test-db
	uv run pytest
