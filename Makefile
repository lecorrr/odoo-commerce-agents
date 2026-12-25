.DEFAULT_GOAL := help
.PHONY: help install format check check-hub check-web test test-db test-odoo test-stack test-keycrm \
	test-browser load audit evals env build demo demo-keycrm up keys status logs down onec backup restore \
	drill purge

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and
# pytest plugins ahead of the virtual environment's.
unexport PYTHONPATH
export TEST_DATABASE_URL ?= postgresql://test:test@127.0.0.1:5461/test
# Compose starts a container again when its settings change, and does not look into the files that are
# mounted. These two are read once, at the start, so their hash is a label of the containers.
export START_FILES := $(shell cat caddy/Caddyfile n8n/start.sh | sha256sum | cut -c 1-16)
# The sandbox runs as long as .env asks for it.
STACK = docker compose $(shell grep -qs '^SANDBOX=.' .env && echo --profile demo)

help:
	@echo "See it work"
	@echo "  demo        start the whole shop with the sandbox; needs Docker and no accounts"
	@echo "  demo-keycrm  the same shop on KeyCRM; make demo goes back to Odoo"
	@echo "  onec        play 1C: send products and stock, take the orders"
	@echo "  status      ask every connected system whether it answers"
	@echo "  logs        follow the logs"
	@echo "  down        stop everything; the data stays"
	@echo "Run it for real (docs/GO_LIVE.md)"
	@echo "  env         write .env with new secrets, or add what a new version needs"
	@echo "  up          build and start what .env describes"
	@echo "  keys        new keys for the hub and n8n in Odoo; needed every 90 days"
	@echo "  backup      copy the databases and Odoo's files into backups/"
	@echo "  restore     put a copy back: make restore FROM=backups/..."
	@echo "  drill       try a copy on another machine, without the keys of the shop: make drill FROM=backups/..."
	@echo "Change it"
	@echo "  install     install what the hub and the website need, from their lock files"
	@echo "  check       every check of the hub and of the website; needs Docker for PostgreSQL"
	@echo "  test-odoo   test the Odoo modules in a real Odoo"
	@echo "  test-stack  test the running demo from a message to a parcel"
	@echo "  test-keycrm  test the running demo on KeyCRM"
	@echo "  test-browser  test the running demo in a browser: the chat, an order, an answer from Odoo"
	@echo "  load        send many customers at once into the running demo: make load CUSTOMERS=\"50 100\""
	@echo "  evals       measure the search and the answers with the model of .env (evals/README.md)"
	@echo "  audit       ask whether a dependency has a known hole"
	@echo "  format      format, and repair what the linter can"
	@echo "Remove it"
	@echo "  purge       show what the project takes on this disk, ask, and free it"

install:
	uv sync --locked
	cd web && pnpm install --frozen-lockfile

format:
	uv run ruff format .
	uv run ruff check --fix .
	cd web && pnpm run format

# Compose reads the whole file, also for this one service, and refuses it without .env.
test-db: env
	@docker compose --profile test up --detach --wait --quiet-pull test-db

check: check-hub check-web

# The rules of the Odoo community, less those about being published by it. A method that returns
# nothing needs no return either.
ODOO_RULES = --load-plugins=pylint_odoo --valid-odoo-versions=20.0 --disable=all --enable=odoolint \
	--disable=manifest-required-author,missing-readme,missing-return

check-hub: test-db
	uv run ruff format --check .
	uv run ruff check .
	uv run --group odoo pylint --score=n $(ODOO_RULES) odoo/addons/*
	uv run shellcheck scripts/*.sh odoo/setup.sh postgres/roles.sh n8n/start.sh
	uv run lint-imports
	uv run mypy
	uv run coverage run -m pytest -m "not stack"
	uv run coverage report

check-web:
	cd web && pnpm run check

test: test-db
	uv run pytest -m "not stack"

test-odoo:
	@scripts/test-odoo.sh

test-stack:
	uv run pytest -m "stack and not keycrm" tests/stack

test-keycrm:
	uv run pytest -m keycrm tests/stack

# Each number is a crowd of its own size: make load CUSTOMERS="50 100 200"
CUSTOMERS ?= 50 100 200
load:
	@scripts/load.sh $(CUSTOMERS)

test-browser:
	cd web && { [ -n "$$CHROMIUM_PATH" ] || pnpm exec playwright install chromium; }
	cd web && pnpm run test:browser

audit:
	@uv export --quiet --locked --no-default-groups --no-emit-project --format requirements-txt \
		| uv run pip-audit --disable-pip --progress-spinner off --requirement /dev/stdin
	cd web && pnpm audit --prod --audit-level=high

evals: test-db
	uv run python -m evals retrieval
	uv run python -m evals dialogues $(ARGS)

env:
	@scripts/env.sh

build:
	docker compose --profile demo build

demo: up
	@scripts/addresses.sh

# For Compose the variables of the shell win over .env, which stays as it is.
demo-keycrm: env
	@grep -q '^SANDBOX=.' .env || { echo "Only the demo has it. A real shop: docs/GO_LIVE.md, 10" >&2; exit 1; }
	@set -a && . ./demo/keycrm.env && $(MAKE) --no-print-directory demo

# The databases come first, and what serves customers last: an upgrade that fails on the way leaves
# the old version at work.
up: env build
	$(STACK) up --detach --wait postgres
	$(STACK) run --rm --no-deps -T migrate
	$(STACK) up --detach --wait odoo
	@scripts/keys.sh --if-needed
	$(STACK) up --detach --wait --remove-orphans

keys:
	@scripts/keys.sh
	$(STACK) up --detach --wait

status:
	@docker compose exec -T api hub check

logs:
	$(STACK) logs --follow --tail=50

down:
	docker compose --profile demo --profile test down

onec:
	@docker compose --profile demo run --rm --no-deps -T -e ONEC_USER -e ONEC_PASSWORD \
		--entrypoint "python -m sandbox.onec" sandbox --url http://api:8060/1c/exchange

backup:
	@scripts/backup.sh

restore:
	@scripts/restore.sh "$(FROM)"

drill:
	@scripts/drill.sh "$(FROM)"

purge:
	@scripts/purge.sh
