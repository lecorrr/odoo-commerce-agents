.DEFAULT_GOAL := help
.PHONY: help install format check

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and
# pytest plugins ahead of the virtual environment's.
unexport PYTHONPATH

help:
	@echo "Change it"
	@echo "  install     install the packages of the lock file"
	@echo "  check       format, linter, types and tests"
	@echo "  format      format, and repair what the linter can"

install:
	uv sync --locked

format:
	uv run ruff format .
	uv run ruff check --fix .

check:
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy
	uv run pytest
