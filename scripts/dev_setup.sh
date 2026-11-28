#!/usr/bin/env bash
# Idempotent dev bootstrap for the cloud container: Postgres + Redis + Python venv + Node deps.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

APP_USER="${DB_USER:-tt_app}"; APP_PASS="${DB_PASSWORD:-tt_app_dev}"
RO_USER="${READONLY_DB_USER:-tt_readonly}"; RO_PASS="${READONLY_DB_PASSWORD:-tt_readonly_dev}"
DB_NAME="${DB_NAME:-timetable}"

pg_ctlcluster 16 main start 2>/dev/null || true
redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes >/dev/null

psql_su() { su postgres -c "psql -v ON_ERROR_STOP=1 -tAq $*"; }
psql_su "-c \"DO \\\$\\\$BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='$APP_USER') THEN CREATE ROLE $APP_USER LOGIN CREATEDB PASSWORD '$APP_PASS'; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='$RO_USER') THEN CREATE ROLE $RO_USER LOGIN PASSWORD '$RO_PASS'; END IF;
END\\\$\\\$;\""
psql_su "-c \"ALTER ROLE $RO_USER SET default_transaction_read_only = on; ALTER ROLE $RO_USER SET statement_timeout = '5s';\""
if [ -z "$(psql_su "-c \"SELECT 1 FROM pg_database WHERE datname='$DB_NAME'\"")" ]; then
  psql_su "-c \"CREATE DATABASE $DB_NAME OWNER $APP_USER\""
fi
psql_su "-d $DB_NAME -c \"CREATE EXTENSION IF NOT EXISTS btree_gist\""

if [ ! -x backend/.venv/bin/python ]; then python3 -m venv backend/.venv; fi
backend/.venv/bin/pip install -q --upgrade pip
backend/.venv/bin/pip install -q -e "backend[dev]"
[ -f backend/.env ] || cp backend/.env.example backend/.env
if [ -f frontend/package.json ]; then (cd frontend && npm install --no-audit --no-fund --loglevel=error); fi
echo "dev setup complete"
