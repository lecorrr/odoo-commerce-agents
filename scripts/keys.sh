#!/bin/sh
# Writes new keys for the hub's and n8n's accounts in Odoo into .env. The old ones stop working.
#   keys.sh              always
#   keys.sh --if-needed  only when Odoo does not take those in .env: none yet, a new database, or
#                        the 90 days are over
set -eu
umask 077
cd "$(dirname "$0")/.."

is_taken() {
    key=$(sed -n "s/^$1=//p" .env)
    [ -n "$key" ] || return 1
    # The key goes in through the standard input, where no list of processes shows it.
    status=$(printf 'Authorization: bearer %s\n' "$key" | docker compose exec -T odoo \
        curl --silent --output /dev/null --write-out '%{http_code}' --max-time 30 --header @- \
        --header 'X-Odoo-Database: odoo' --header 'Content-Type: application/json' --data '{}' \
        http://localhost:8069/json/2/res.users/context_get) || true
    case $status in
        200) ;;
        401) return 1 ;;
        *) echo "Odoo answered $status when it was asked about $1" >&2; exit 1 ;;
    esac
}

if [ "${1:-}" = --if-needed ] && is_taken ODOO_API_KEY && is_taken ODOO_AUTOMATION_KEY; then
    exit
fi
keys=$(docker compose --progress=quiet run --rm --no-deps -T odoo-setup keys | grep '^ODOO_[A-Z_]*KEY=.')
# Both or nothing: half an answer would leave one of the two programs outside.
[ "$(printf '%s\n' "$keys" | wc -l)" -eq 2 ] || { echo "Odoo gave no keys" >&2; exit 1; }

# Beside .env and then moved over it, so there is no moment with half a file.
draft=$(mktemp .env.XXXXXX)
trap 'rm -f "$draft"' EXIT
grep -v -e '^ODOO_API_KEY=' -e '^ODOO_AUTOMATION_KEY=' .env > "$draft"
printf '%s\n' "$keys" >> "$draft"
mv "$draft" .env
echo "Wrote new keys for Odoo into .env. They live 90 days; then make up or make keys renews them."
