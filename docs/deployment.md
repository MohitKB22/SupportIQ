# Deployment

## Public demo

The root `Dockerfile` holds everything: browser app, API, background jobs and a small database with the sample data. In Render choose New, Blueprint, and pick the repository. `render.yaml` does the rest, on free plans.

**It keeps nothing.** Each start moves the sample dates to today and forgets what visitors changed, including organizations they created. A free service sleeps when nobody visits, and the first visit after that can take a minute or two.

## Real use

You need PostgreSQL 16 or newer with pgvector, Redis, and a host that runs Docker, for example Render paid plans, Railway, or your own server with `docker-compose.yml`.

1. Build `backend/Dockerfile` with `backend` as the context. Run it three times: the API (its default command, with `RUN_MIGRATIONS=1`), one or more workers (`celery -A app.workers.celery_app worker`), and exactly one scheduler (`celery -A app.workers.celery_app beat`).
2. Set `APP_ENV=production`, `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY` and `FRONTEND_URL`. The full list is in `.env.example`. Leave `DEMO_LOGIN` out.
3. Keep uploads with `STORAGE_PROVIDER=s3` and the `S3_*` values, because most hosts empty the disk on each deploy.
4. Serve the browser app from the same address as the API. `frontend/Dockerfile` does this with nginx. On Vercel: put your API's host in `frontend/vercel.json`, import the repository with `frontend` as the root directory, and set `VITE_WS_URL=wss://YOUR-API`.
5. Wait until `/ready` answers `ready`.

## Railway

Create a service from `backend/` (it uses the Dockerfile), add PostgreSQL with pgvector and Redis, and set the variables from step 2 above.

## Database

The database user must own the database and be allowed to create a role, because the first migrations add `supportiq_app` and the `vector` extension. If your host forbids this, an administrator can run:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE supportiq_app NOLOGIN;
GRANT supportiq_app TO your_user;
```

`alembic upgrade head` updates the tables. `alembic downgrade -1` undoes the last step.

## Checks and problems

| Sign | Meaning |
| --- | --- |
| `/health` | The process runs |
| `/ready` | Database and Redis answer, and tables exist |
| Sign-in works but the next page asks again | The app and API are on different addresses. Check `vercel.json` |
| No live updates | `VITE_WS_URL` is missing, or `FRONTEND_URL` does not match the address in the browser |
| Tickets stay unclassified | The worker is not running |
