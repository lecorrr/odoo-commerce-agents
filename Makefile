.DEFAULT_GOAL := help
.PHONY: help install format check test test-db test-odoo env

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and
# pytest plugins ahead of the virtual environment's.
unexport PYTHONPATH
export TEST_DATABASE_URL ?= postgresql://test:test@127.0.0.1:5461/test

help:
	@echo "Run it for real (docs/GO_LIVE.md)"
	@echo "  env         write .env with new secrets, or add what a new version needs"
	@echo "Change it"
	@echo "  install     install the packages of the lock file"
	@echo "  check       format, linter, types and tests; needs Docker for PostgreSQL"
	@echo "  test-odoo   test the Odoo modules in a real Odoo"
	@echo "  format      format, and repair what the linter can"

install:
	uv sync --locked

format:
	uv run ruff format .
	uv run ruff check --fix .

test-db:
	@docker compose --profile test up --detach --wait --quiet-pull test-db

# The rules of the Odoo community, less those about being published by it. A method that returns
# nothing needs no return either.
ODOO_RULES = --load-plugins=pylint_odoo --valid-odoo-versions=20.0 --disable=all --enable=odoolint \
	--disable=manifest-required-author,missing-readme,missing-return

check: test-db
	uv run ruff format --check .
	uv run ruff check .
	uv run --group odoo pylint --score=n $(ODOO_RULES) odoo/addons/*
	uv run shellcheck scripts/*.sh odoo/setup.sh
	uv run lint-imports
	uv run mypy
	uv run coverage run -m pytest
	uv run coverage report

test: test-db
	uv run pytest

test-odoo:
	@scripts/test-odoo.sh

env:
	@scripts/env.sh
