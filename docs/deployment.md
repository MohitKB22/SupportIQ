# Deployment

The browser app goes to Vercel. The API, worker, PostgreSQL and Redis go to Render or any host that runs Docker.

## 1. API on Render

1. Push the repository to GitHub.
2. In Render choose New, Blueprint, and pick the repository. `render.yaml` creates the API, database and Redis.
3. Fill in `FRONTEND_URL` once you know the Vercel address, and `ANTHROPIC_API_KEY` if you have one.
4. Wait until `https://YOUR-API.onrender.com/ready` answers `ready`.

The blueprint sets up a **public demo**: `APP_ENV=demo`, role sign-in on, sample data loaded at the first start. For real customers use `APP_ENV=production` and delete `DEMO_LOGIN`.

`RUN_WORKER=1` runs the API and the background jobs in one container, which suits a demo. Free services sleep when idle, and SLA warnings wait until the next visit. For real use, set it to `0` and add one worker (`celery -A app.workers.celery_app worker`) and exactly one scheduler (`celery -A app.workers.celery_app beat`).

**Files.** The disk of a Render web service is emptied on each deploy. Set `STORAGE_PROVIDER=s3` and the `S3_*` values to keep uploads.

## 2. Browser app on Vercel

1. In `frontend/vercel.json`, replace `YOUR-API.onrender.com` with your API's host. The app and API then share one address, which the cookies need.
2. Import the repository with `frontend` as the root directory.
3. Add the variable `VITE_WS_URL=wss://YOUR-API.onrender.com`. Live updates connect straight to the API.
4. Deploy, then set `FRONTEND_URL` on Render to the final address.

## Railway

Create a service from `backend/` (it uses the Dockerfile), add PostgreSQL with pgvector and Redis, and set the same variables as in `render.yaml`.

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
