#!/bin/sh
# Starts the API. Two switches help on hosts that run a single service:
#   RUN_MIGRATIONS=1  applies database migrations first
#   RUN_WORKER=1      also runs the background worker and the scheduler in this container
set -e
# Render tells a service its own address. It is the browser address too when STATIC_DIR is used.
export FRONTEND_URL="${FRONTEND_URL:-$RENDER_EXTERNAL_URL}"
[ -z "$FRONTEND_URL" ] && unset FRONTEND_URL
[ "$RUN_MIGRATIONS" = "1" ] && alembic upgrade head
[ "$RUN_WORKER" = "1" ] && celery -A app.workers.celery_app worker --beat --schedule /tmp/beat --concurrency 1 --loglevel info &
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
