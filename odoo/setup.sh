#!/bin/sh
# setup.sh        create the database or upgrade our modules, then add what the shop still lacks
# setup.sh keys   new API keys for the hub and n8n, as lines for .env; the old ones stop working
#
# Runs in the image of Odoo, with PGHOST, PGUSER and PGPASSWORD set. Safe to run again.
set -eu
export LC_ALL=C.UTF-8 # the locale that the image names is not installed in it
database=odoo         # as in odoo.conf

fill() { odoo shell --no-http --log-level=warn < /opt/shop/setup.py; }

if [ "${1:-}" = keys ]; then
  ONLY_KEYS=1 fill
  exit
fi

if [ -z "$(psql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '$database'")" ]; then
  echo "Creating the database. This takes a few minutes, once." >&2
  odoo db init "$database" --country UA --language uk_UA
  psql -d "$database" -qc "REVOKE CONNECT ON DATABASE \"$database\" FROM PUBLIC"
elif [ -z "$(psql -d "$database" -Atc "SELECT to_regclass('ir_module_module')")" ]; then
  # Nothing is deleted here on a guess: an empty database can be a restore that is still running.
  echo "The database «$database» exists, but Odoo is not in it. An earlier setup was cut short." >&2
  echo "If nothing in it is needed, drop it and start again." >&2
  exit 1
fi

# Odoo calls a module outdated when its version has grown. A change of ours without a new version
# would be left out, and nothing would say so. Here the files decide, and the version of Odoo.
#
# With another image Compose has stopped Odoo by now. When only .env has changed, Odoo is at work,
# and it refuses these commands while one of its scheduled jobs runs.
MODULES=$(cd /opt/shop/addons && { odoo --version; find . -type f ! -name '*.pyc' -exec sha256sum {} + | sort -k 2; } |
  sha256sum | cut -d ' ' -f 1)
export MODULES
known=$(psql -d "$database" -Atc "SELECT value FROM ir_config_parameter WHERE key = 'commerce.modules'")
if [ "$known" != "$MODULES" ]; then
  older=$(psql -d "$database" -Atc "SELECT name FROM ir_module_module WHERE name = 'commerce_onec' AND state = 'installed'")
  odoo module install sale_management commerce_assistant commerce_marketplace commerce_onec
  if [ -n "$older" ]; then
    odoo module upgrade --outdated all
    odoo module upgrade commerce_hub_link delivery_novaposhta commerce_assistant commerce_marketplace commerce_onec
  fi
fi
fill
