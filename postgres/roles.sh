#!/bin/sh
# Runs once, when the volume is new: a database for each program, and roles that can do what their
# program needs and no more.
set -eu
psql --username "$POSTGRES_USER" --dbname postgres --no-psqlrc --set ON_ERROR_STOP=1 <<'SQL'
\getenv odoo_password ODOO_DB_PASSWORD
\getenv n8n_password N8N_DB_PASSWORD
\getenv hub_owner_password HUB_OWNER_PASSWORD
\getenv hub_app_password HUB_APP_PASSWORD

-- Odoo creates its own database.
CREATE ROLE odoo LOGIN CREATEDB PASSWORD :'odoo_password';
CREATE ROLE n8n LOGIN PASSWORD :'n8n_password';
-- The migrations of the hub change tables. The hub itself can only read and write rows.
CREATE ROLE hub_owner LOGIN PASSWORD :'hub_owner_password';
CREATE ROLE hub_app LOGIN PASSWORD :'hub_app_password';

CREATE DATABASE n8n OWNER n8n;
CREATE DATABASE hub OWNER hub_owner;
REVOKE CONNECT ON DATABASE n8n, hub FROM PUBLIC;
GRANT CONNECT ON DATABASE hub TO hub_app;

\connect hub
CREATE EXTENSION vector;
CREATE EXTENSION pg_trgm;
ALTER DEFAULT PRIVILEGES FOR ROLE hub_owner GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO hub_app;
ALTER DEFAULT PRIVILEGES FOR ROLE hub_owner GRANT USAGE ON SEQUENCES TO hub_app;
SQL
