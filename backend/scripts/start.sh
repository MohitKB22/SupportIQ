#!/bin/sh
# Starts the API. Two switches help on hosts that run a single service:
#   RUN_MIGRATIONS=1  applies database migrations first
#   RUN_WORKER=1      also runs the background worker and the scheduler in this container
set -e
[ "$RUN_MIGRATIONS" = "1" ] && alembic upgrade head
# Loads sample data into an empty demo database. The seed itself refuses production and a database with data.
[ "$APP_ENV" = "demo" ] && { python -m app.seed || true; }
[ "$RUN_WORKER" = "1" ] && celery -A app.workers.celery_app worker --beat --schedule /tmp/beat --concurrency 1 --loglevel info &
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
