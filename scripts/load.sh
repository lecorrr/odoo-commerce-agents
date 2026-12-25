#!/bin/sh
# load.sh <customers>...  so many customers at once in the running demo, from fewer to more
#
# The worker gets the scripted model for this time, whatever .env says: hundreds of dialogues with a
# real one cost money. It takes as long for each step as a real one does.
set -eu
cd "$(dirname "$0")/.."

backoffice=$(docker compose exec -T api sh -c 'echo "${BACKOFFICE:-odoo}"') || backoffice=
if [ "$backoffice" != odoo ] || ! grep -q '^SANDBOX=.' .env; then
    echo "This needs the running demo with Odoo: make demo" >&2
    exit 1
fi

start_worker() { env "$@" docker compose --progress=quiet up --detach --wait --no-deps worker; }

finish() {
    if [ $? = 1 ]; then
        echo "The last warnings of the worker, whose log ends here:" >&2
        docker compose logs --no-log-prefix worker | grep -v '"level": "info"' | tail -n 20 >&2
    fi
    start_worker -u ANSWERS_AT_ONCE
}
trap finish EXIT
trap 'exit 130' INT TERM

start_worker LLM_PROVIDER=scripted LLM_SCRIPTED_SECONDS="${MODEL_SECONDS:-2}"
uv run python -m tests.load "$@"
