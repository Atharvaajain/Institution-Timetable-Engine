#!/bin/bash
# Runs once when the database volume is first created (official postgres image entrypoint).
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username postgres <<SQL
CREATE ROLE "${DB_USER}" LOGIN PASSWORD '${DB_PASSWORD}';
CREATE ROLE "${READONLY_DB_USER}" LOGIN PASSWORD '${READONLY_DB_PASSWORD}';
ALTER ROLE "${READONLY_DB_USER}" SET default_transaction_read_only = on;
ALTER ROLE "${READONLY_DB_USER}" SET statement_timeout = '5s';
CREATE DATABASE "${DB_NAME}" OWNER "${DB_USER}";
\connect "${DB_NAME}"
CREATE EXTENSION IF NOT EXISTS btree_gist;
SQL
