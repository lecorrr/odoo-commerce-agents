#!/bin/sh
# n8n takes the owner's password as a bcrypt hash only, and .env holds the password itself. Without
# an owner, the first one to open the page would become it.
set -eu
N8N_INSTANCE_OWNER_PASSWORD_HASH=$(cd /usr/local/lib/node_modules/n8n && node --eval \
    'console.log(require("bcryptjs").hashSync(process.env.N8N_OWNER_PASSWORD, 12))')
export N8N_INSTANCE_OWNER_PASSWORD_HASH
unset N8N_OWNER_PASSWORD
exec n8n start
