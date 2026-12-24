#!/bin/sh
# Writes .env from .env.example with new secrets. In an .env that is there already it only adds
# the variables that a newer version has brought. Without SANDBOX those of the shop's accounts are
# added empty: a deleted line must not lead real customers' orders into the sandbox.
set -eu
umask 077
cd "$(dirname "$0")/.."

new=no
[ -e .env ] || new=yes
touch .env
# A file that was edited by hand may end without a line break.
[ -z "$(tail -c 1 .env)" ] || echo >> .env

accounts=no
while IFS= read -r line; do
    name=${line%%=*}
    value=${line#*=}
    case $line in
        [A-Z]*=*) ;;
        *)
            case $line in
                "# --- Accounts of the shop"*) accounts=yes ;;
                "# ---"*) accounts=no ;;
            esac
            [ "$new" = no ] || printf '%s\n' "$line" >> .env
            continue
            ;;
    esac
    if grep -q "^$name=" .env; then
        continue
    fi
    if [ "$accounts$new" = yesno ] && ! grep -q '^SANDBOX=.' .env; then
        printf '%s=\n' "$name" >> .env
        echo "added $name, empty"
        continue
    fi
    case $name in
        *_PASSWORD | *_SECRET | AUTOMATION_TOKEN | TEAM_WEBHOOK_TOKEN | LEAD_FORM_TOKEN | META_VERIFY_TOKEN | N8N_ENCRYPTION_KEY)
            [ -n "$value" ] || value=$(openssl rand -hex 24)
            ;;
    esac
    printf '%s=%s\n' "$name" "$value" >> .env
    [ "$new" = yes ] || echo "added $name"
done < .env.example

if [ "$new" = yes ]; then
    echo "Wrote .env with new secrets."
fi
