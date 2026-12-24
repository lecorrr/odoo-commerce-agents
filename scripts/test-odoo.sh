#!/bin/sh
# Tests our modules in a real Odoo, each on a database of its own and all at the same time.
#   test-odoo.sh                every module
#   test-odoo.sh commerce_onec  one of them
# It uses its own containers and removes them, so a running shop is not touched.
set -eu
cd "$(dirname "$0")/.."

[ $# -gt 0 ] || set -- commerce_hub_link delivery_novaposhta commerce_assistant commerce_marketplace commerce_onec
name=odoo-commerce-agents-test
logs=$(mktemp -d)

clean_up() {
    docker ps --all --quiet --filter "label=$name" | xargs -r docker rm --force --volumes > /dev/null
    docker network rm "$name" > /dev/null 2>&1 || true
}
trap clean_up EXIT
trap 'exit 130' INT TERM
clean_up

in_odoo() {
    docker run --rm --label "$name" --network "$name" --volume "$PWD/odoo/addons:/mnt/extra-addons:ro" \
        --env PGHOST=database --env PGUSER=odoo --env PGPASSWORD=odoo \
        --entrypoint sh odoo:20.0-20261215 -c "$1"
}

test_module() {
    in_odoo "psql -qd postgres -c 'CREATE DATABASE $1 TEMPLATE base' \
        && odoo -d $1 -i $1 --test-tags /$1 --stop-after-init --log-level=warn \
            --log-handler=odoo.tests.result:INFO" > "$logs/$1.log" 2>&1 || return 1
    in_odoo "odoo i18n export -d $1 -l uk_UA -o - $1" > "$logs/$1.po" 2>> "$logs/$1.log"
    texts "$logs/$1.po" > "$logs/$1.texts"
    texts "odoo/addons/$1/i18n/uk.po" > "$logs/$1.known"
    LC_ALL=C comm -23 "$logs/$1.texts" "$logs/$1.known" > "$logs/$1.missing"
    [ ! -s "$logs/$1.missing" ] || { echo "Not in i18n/uk.po:"; cat "$logs/$1.missing"; return 1; } >> "$logs/$1.log"
}

# The texts to translate, one on a line. A long one is broken into several strings in the file.
texts() {
    awk '
        /^msgid "/ { sub(/^msgid "/, ""); sub(/"$/, ""); text = $0; open = 1; next }
        open && /^"/ { sub(/^"/, ""); sub(/"$/, ""); text = text $0; next }
        open { if (text != "") print text; open = 0 }
    ' "$1" | LC_ALL=C sort -u
}

# From the range that is reserved for tests, as SUBNET in .env.example, and beside it.
docker network create --subnet 198.18.60.64/26 "$name" > /dev/null
docker run --detach --label "$name" --network "$name" --network-alias database \
    --tmpfs /var/lib/postgresql --env POSTGRES_USER=odoo --env POSTGRES_PASSWORD=odoo \
    pgvector/pgvector:pg18-trixie postgres -c fsync=off -c max_connections=200 > /dev/null

echo "Preparing a database with the parts of Odoo that our modules build on."
in_odoo "until pg_isready -qh database; do sleep 1; done
    odoo db init base --country UA --language uk_UA \
    && odoo module install -d base sale_management sale_stock stock_delivery sale_crm" \
    > "$logs/base.log" 2>&1 || { tail -40 "$logs/base.log"; exit 1; }

for module in "$@"; do
    test_module "$module" &
    echo "$! $module" >> "$logs/running"
done
result=0
while read -r process module; do
    outcome=passed
    wait "$process" || outcome=FAILED
    # Odoo ends well also when it found no test at all.
    count=$(grep -o "[0-9]* failed, [0-9]* error(s) of [1-9][0-9]* tests" "$logs/$module.log" | tail -1)
    [ -n "$count" ] || outcome=FAILED
    echo "$module: $outcome${count:+, $count}"
    [ "$outcome" = passed ] || { result=1; grep -v " WARNING " "$logs/$module.log" | tail -60; }
done < "$logs/running"
[ "$result" -ne 0 ] || rm -r "$logs"
exit "$result"
