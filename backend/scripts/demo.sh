#!/bin/sh
# "demo.sh build" creates the sample database while the image is made. "demo.sh" starts the demo.
set -e
start_db() { pg_ctl start -w -s -l /tmp/pg.log -o "-k /tmp -c listen_addresses= -c shared_buffers=24MB -c max_connections=40 -c fsync=off -c jit=off"; }

if [ "$1" = "build" ]; then
  initdb -U app --auth=trust -E UTF8 --locale=C.UTF-8 > /dev/null
  start_db
  createdb -U app supportiq
  # These two only satisfy the start-up checks for this step. They are not kept.
  export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" FRONTEND_URL=https://build.invalid
  alembic upgrade head
  python -m app.seed
  date +%s > /demo/made
  pg_ctl stop -w -s
  exit 0
fi

# Sessions end with the data they belong to, so a new secret at each start is right here.
export JWT_SECRET_KEY="${JWT_SECRET_KEY:-$(head -c 48 /dev/urandom | base64 -w0)}"
start_db
psql -U app -d supportiq -q -v ON_ERROR_STOP=1 -v made="$(cat /demo/made)" -f scripts/move_dates.sql
date +%s > /demo/made
exec sh scripts/start.sh
