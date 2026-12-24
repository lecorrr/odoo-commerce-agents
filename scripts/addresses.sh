#!/bin/sh
# What to open after make demo.
set -eu
cd "$(dirname "$0")/.."

setting() { sed -n "s/^$1=//p" .env; }

sandbox="the customer's phone, parcels and marketplaces of the sandbox"
odoo="Odoo: sign in as admin with $(setting ODOO_ADMIN_PASSWORD)"
if [ "${BACKOFFICE:-$(setting BACKOFFICE)}" = keycrm ]; then
    sandbox="the customer's phone, and what has come to KeyCRM"
    odoo="Odoo, which this shop does not use"
fi

cat <<TEXT

The shop is running, version $(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml):
  http://127.0.0.1:$(setting WEB_PORT)   the website with the chat
  http://127.0.0.1:$(setting SANDBOX_PORT)   $sandbox
  http://127.0.0.1:$(setting ODOO_PORT)   $odoo
  http://127.0.0.1:$(setting N8N_PORT)   n8n: sign in as $(setting N8N_OWNER_EMAIL) with $(setting N8N_OWNER_PASSWORD)
TEXT
