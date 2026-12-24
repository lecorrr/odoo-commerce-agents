#!/bin/sh
# drill.sh backups/<time>: sets up a copy of the shop from a backup, to see that the backup is good
# and how long a restore takes. For a machine without a shop, in a fresh copy of the project.
#
# With its keys the copy would answer the shop's customers and send out parcels, so it gets none.
set -eu
umask 077
cd "$(dirname "$0")/.."

from=${1:-}
[ -f "$from/SHA256SUMS" ] || { echo "Say which: make drill FROM=backups/<time>" >&2; exit 2; }
if [ -e .env ] || [ -n "$(docker volume ls --quiet --filter label=com.docker.compose.project=odoo-commerce-agents)" ]; then
    echo "There is a shop on this machine already. A drill needs one without: docs/runbooks/backup.md" >&2
    exit 1
fi
begin=$(date +%s)

cp "$from/env" .env
if ! grep -q '^SANDBOX=.' .env; then
    accounts=$(sed -n '/^# --- Accounts of the shop/,/^# ---/ s/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' .env.example)
    for name in $accounts LLM_BASE_URL ANTHROPIC_API_KEY OPENAI_API_KEY \
        EMBEDDINGS_BASE_URL EMBEDDINGS_MODEL EMBEDDINGS_API_KEY; do
        sed -i "s/^$name=.*/$name=/" .env
    done
    # A model without a key, no KeyCRM, a team that nobody writes to, and no certificates for the
    # shop's names.
    sed -i -e 's/^LLM_PROVIDER=.*/LLM_PROVIDER=scripted/' -e 's/^LLM_MODEL=.*/LLM_MODEL=/' \
        -e 's/^BACKOFFICE=.*/BACKOFFICE=odoo/' \
        -e 's/^TEAM_BOT_TOKEN=.*/TEAM_BOT_TOKEN=none/' -e 's/^TEAM_CHAT_ID=.*/TEAM_CHAT_ID=0/' \
        -e 's/^COMPOSE_FILE=.*/COMPOSE_FILE=compose.yaml/' .env
fi

make --silent build
echo restore | scripts/restore.sh "$from"
if ! grep -q '^SANDBOX=.' .env; then
    docker compose run --rm --no-deps -T --entrypoint odoo odoo-setup neutralize
fi
make --silent up
make --silent status
echo "The copy was ready after $((($(date +%s) - begin + 59) / 60)) minutes. Look around in it: orders, chats, stock."
echo "Then make purge deletes it."
