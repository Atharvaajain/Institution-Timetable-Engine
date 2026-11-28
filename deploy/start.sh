#!/bin/sh
# Container entrypoint: apply migrations, prepare roles and data, then serve. Safe to run on every start.
set -eu
cd "${APP_DIR:-/app}"

python manage.py migrate --noinput
python manage.py setup_readonly_role || echo "warning: read-only role setup failed; chatbot tools stay disabled"
python manage.py recover_generation_jobs || echo "warning: could not recover generation jobs"

# Platform superuser from environment variables (free hosting tiers often have no shell access).
if [ -n "${DJANGO_SUPERUSER_EMAIL:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python manage.py createsuperuser --noinput >/dev/null 2>&1 && echo "Platform superuser created." \
    || echo "Platform superuser already exists."
fi
# Optional demo institution (never enabled by default).
if [ "${SEED_DEMO:-0}" = "1" ]; then
  python manage.py seed_demo --if-missing || echo "warning: demo data not created (set DEMO_ADMIN_PASSWORD)"
fi
# Single-instance hosting (e.g. free tiers): run the generation worker inside this container.
if [ "${RUN_WORKER:-0}" = "1" ]; then
  celery -A config worker --pool=solo --concurrency=1 --loglevel=INFO &
fi

exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers "${WEB_CONCURRENCY:-2}" \
  --threads "${GUNICORN_THREADS:-4}" --timeout 120 --no-control-socket --access-logfile - --error-logfile -
