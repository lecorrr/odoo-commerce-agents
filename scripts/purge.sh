#!/bin/sh
# Shows what the project takes on this disk, and frees what you agree to.
#   purge.sh        asks before each part
#   purge.sh --yes  frees all that is the project's own, without a question
# The source, .env, backups/ and evals/runs/ stay: nothing could bring them back.
set -eu
cd "$(dirname "$0")/.."

project=odoo-commerce-agents
ask=yes
case ${1:-} in
    "") ;;
    --yes) ask=no ;;
    *) sed -n '2,5s/^# //p' "$0" >&2; exit 2 ;;
esac

agrees() {
    [ "$ask" = yes ] || return 0
    printf '%s [y/N] ' "$1"
    read -r reply || reply=
    case $reply in [yY] | [yY][eE][sS]) ;; *) return 1 ;; esac
}

# show <title> <lines>
show() { [ -z "$2" ] || printf '  %s\n%s\n' "$1" "$(printf '%s\n' "$2" | sed 's/^/    /')"; }

# --- What belongs to this project alone
containers() {
    docker ps --all --quiet --filter "label=com.docker.compose.project=$project"
    docker ps --all --quiet --filter "label=$project-test"
}
volumes() { docker volume ls --quiet --filter "label=com.docker.compose.project=$project"; }
networks() { docker network ls --quiet --filter "label=com.docker.compose.project=$project"; }
images() { docker image ls --format '{{.Repository}}:{{.Tag}}' --filter "reference=$project*"; }
folders() {
    for folder in .venv .coverage .dmypy.json .hypothesis .import_linter_cache .mypy_cache \
        .pytest_cache .ruff_cache web/node_modules web/.next web/next-env.d.ts \
        web/tsconfig.tsbuildinfo web/test-results web/playwright-report; do
        [ ! -e "$folder" ] || echo "$folder"
    done
    find src tests evals n8n odoo -name __pycache__ -prune
}

# --- What was pulled for it, and other projects may use too
pulled_images() {
    {
        sed -n 's/^ *image: //p' compose*.yaml
        sed -n -e 's/^ARG [A-Z]*_IMAGE=//p' -e 's/^FROM //p' Dockerfile ./*/Dockerfile
    } | grep -v -e '\$' -e "^$project" | sort -u | while read -r image; do
        [ -z "$(docker image ls --quiet "$image")" ] || echo "$image"
    done
}

# with_size <the field of Docker's report> <names>
with_size() {
    docker system df --verbose --format "
{{- range .Images}}{{println (print .Repository \":\" .Tag) .$1}}{{end}}
{{- range .Volumes}}{{println .Name .Size}}{{end}}" |
        NAMES=$2 awk '
            BEGIN { count = split(ENVIRON["NAMES"], names, "\n"); for (i in names) wanted[names[i]] }
            $1 in wanted { printf "%-9s %s\n", $2, $1 }'
}

show_own() {
    show "Containers" "$(containers | wc -l)"
    [ -z "$(volumes)" ] || show "Data, with every order and chat" "$(with_size Size "$(volumes)")"
    [ -z "$(images)" ] || show "Images" "$(with_size UniqueSize "$(images)")"
    show "Dependencies and caches" "$(folders | grep -v __pycache__ | xargs -r du -sh)"
}

delete_own() {
    containers | xargs -r docker rm --force --volumes > /dev/null
    volumes | xargs -r docker volume rm > /dev/null
    networks | xargs -r docker network rm > /dev/null
    images | xargs -r docker image rm --force > /dev/null
    folders | xargs -r rm -rf
    left=$(containers; volumes; networks; images; folders)
    [ -z "$left" ] || { show "This is still here:" "$left" >&2; exit 1; }
    echo "Deleted."
}

if [ -n "$(containers; volumes; images; folders)" ]; then
    echo "The project's own:"
    show_own
    [ ! -d backups ] || echo "  backups/ stays: $(du -sh backups | cut -f1)"
    if agrees "Delete all of this?"; then delete_own; fi
else
    echo "Nothing of the project's own is left."
fi
[ "$ask" = yes ] || exit 0

pulled=$(pulled_images)
if [ -n "$pulled" ]; then
    echo
    echo "Pulled for the project, and perhaps used by others too:"
    show "Images" "$(with_size Size "$pulled")"
    if agrees "Delete those that no container uses?"; then
        for image in $pulled; do
            if docker image rm "$image" > /dev/null 2>&1; then
                echo "  deleted $image"
            else
                echo "  kept $image: a container uses it"
            fi
        done
    fi
fi

echo
cache=$(docker system df --format '{{.Type}} {{.Size}}' | sed -n 's/^Build Cache //p')
echo "Docker's build cache, $cache, holds the builds of all your projects."
if agrees "Clear it? Their next builds take longer, once."; then
    docker builder prune --all --force | tail -1
fi

cat <<TEXT

Outside of Docker, copies for all your projects are kept here. To clear what none of them needs:
  uv cache prune
  pnpm store prune
The browser of make test-browser is in ~/.cache/ms-playwright.
TEXT
