#!/bin/sh
# restore.sh backups/<time>: replaces the databases and Odoo's files with those of a backup.
set -eu
cd "$(dirname "$0")/.."

from=${1:-}
[ -f "$from/SHA256SUMS" ] || { echo "Say which: make restore FROM=backups/<time>" >&2; ls backups 2> /dev/null >&2 || true; exit 2; }
(cd "$from" && sha256sum --check --quiet SHA256SUMS)

printf 'This replaces everything the shop has now with %s. Type restore to go on: ' "$from"
read -r answer
[ -t 0 ] || echo # make drill answers without a terminal, and nobody has pressed Enter
[ "$answer" = restore ] || { echo "Nothing was changed."; exit 1; }

sql() { docker compose exec -T postgres psql --username postgres --quiet --set ON_ERROR_STOP=1 "$@"; }

docker compose --profile demo stop odoo api worker n8n web 2> /dev/null || true
docker compose up --detach --wait postgres
for database in odoo hub n8n; do
    owner=$database
    [ "$database" != hub ] || owner=hub_owner
    sql --command "DROP DATABASE IF EXISTS $database WITH (FORCE)" --command "CREATE DATABASE $database OWNER $owner"
    sql --command "REVOKE CONNECT ON DATABASE $database FROM PUBLIC"
    docker compose exec -T postgres pg_restore --username postgres --dbname "$database" --exit-on-error < "$from/$database.dump"
done
sql --command "GRANT CONNECT ON DATABASE hub TO hub_app"
docker compose run --rm --no-deps -T --entrypoint sh odoo -c \
    'rm -rf /var/lib/odoo/filestore && tar --extract --gzip --directory /var/lib/odoo' < "$from/odoo-files.tar.gz"
if ! cmp -s .env "$from/env"; then
    echo "The .env of the backup differs from this one. If keys were renewed since, run: make keys"
fi
echo "Restored. Start the shop with make up."
