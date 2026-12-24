#!/bin/sh
# Copies everything that cannot be made again into backups/<time>/: the databases, Odoo's files and
# .env, whose keys open the rest. The shop keeps running.
#   KEEP=14 backup.sh   then removes all but the newest 14
set -eu
umask 077
cd "$(dirname "$0")/.."
case ${KEEP:-1} in *[!0-9]* | 0) echo "KEEP is a number from 1, not «$KEEP»" >&2; exit 2 ;; esac

target=backups/$(date -u +%Y%m%dT%H%M%SZ)
draft=$target.unfinished
mkdir -p "$draft"
trap 'rm -rf "$draft"' EXIT

for database in odoo hub n8n; do
    docker compose exec -T postgres pg_dump --username postgres --format custom "$database" > "$draft/$database.dump"
done
# After the database: a file that is newer than its row does no harm, a missing one does. At 1 tar
# says that somebody added a file while it read. Only 2 means that something could not be read.
docker compose exec -T odoo sh -c 'tar --create --gzip --directory /var/lib/odoo filestore || [ $? -eq 1 ]' \
    > "$draft/odoo-files.tar.gz"
cp .env "$draft/env"
(cd "$draft" && sha256sum -- * > SHA256SUMS)
mv "$draft" "$target"
du -sh "$target"
if [ -n "${KEEP:-}" ]; then
    find backups -mindepth 1 -maxdepth 1 -type d -name '20*Z' | sort -r | tail -n +"$((KEEP + 1))" | xargs -r rm -r --
fi
echo "Keep a copy on another machine, and encrypted: it holds customers and keys."
