# SupportIQ

IT support desk for many organizations: tickets, incidents, SLA deadlines, a knowledge base, automation rules, AI suggestions with sources, and a separate customer portal.

**Live demo:** https://support-iq-mauve.vercel.app. Pick a role to enter. The page opens at once. The free server behind it sleeps when nobody visits, so the first workspace can take about a minute. The sample data resets each time the server wakes.

**Built with** React 19, TypeScript, Vite, Tailwind CSS, Radix/shadcn-style components, TanStack Query, FastAPI, SQLAlchemy 2, PostgreSQL with pgvector, Redis, Celery and an MCP server.

## Start with Docker

```bash
cp .env.example .env         # fill in JWT_SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build -d
docker compose run --rm seed # sample data, once
```

Open http://localhost:8080 and choose a role.

## Start without Docker

You need Python 3.13, Node 22, Redis 7 and PostgreSQL 16 with pgvector.

```bash
psql -U postgres -c "CREATE ROLE supportiq LOGIN CREATEROLE PASSWORD 'supportiq'" -c "CREATE DATABASE supportiq OWNER supportiq"
psql -U postgres -d supportiq -c "CREATE EXTENSION vector"

cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
export DEMO_LOGIN=true                            # Windows PowerShell: $env:DEMO_LOGIN="true"
alembic upgrade head && python -m app.seed
uvicorn app.main:app --reload

# second terminal: background jobs (on Windows add --pool solo, and run beat on its own)
celery -A app.workers.celery_app worker --beat

# third terminal
cd frontend && npm install && npm run dev         # http://localhost:5173
```

## How people get in

The welcome page asks for a role, then opens that role's workspace. The account menu switches roles.

| Role card | Opens | Account |
| --- | --- | --- |
| Customer | Customer portal | meera.kulkarni@sahyadrilogistics.demo |
| Support agent | Agent workspace | sneha.iyer@meridian.demo |
| Administrator | Everything, including Settings | priya.nair@meridian.demo |

This needs `DEMO_LOGIN=true`. Without it, the cards lead to the normal sign-in form. The API refuses to start with `APP_ENV=production` and `DEMO_LOGIN=true` together.

**Local development only:** every sample account also has the password `Demo-pass-2026`. Others to try: `ayesha.khan@meridian.demo` (manager), `leela.krishnan@kaveri.demo` (owner of the second organization), `platform@supportiq.demo` (platform administrator). With `APP_ENV=demo` the seed gives them a random password that nobody knows.

## What is inside

The sidebar holds the daily work: Dashboard, Tickets (all, my queue, service requests, incidents), Customers, Knowledge Base, AI Assistant and Reports. **Settings** holds the rest: agents, teams, SLA, automation, organization, users, roles, integrations, audit logs and billing.

## Optional services

| Service | Setting | Without it |
| --- | --- | --- |
| Claude or OpenAI | `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` | Keyword rules answer, and the page says so |
| Search by meaning | `EMBEDDING_MODEL` | Search matches words |
| Email | `SMTP_HOST` | Only in-app notifications |
| S3 files | `STORAGE_PROVIDER=s3` | Files stay on the server's disk |

No payment provider is connected. Changing the plan sets the number of seats and charges nothing.

## Tests

```bash
cd backend && ruff check . && pytest     # needs TEST_DATABASE_URL and TEST_REDIS_URL, see tests/conftest.py
cd frontend && npm run typecheck && npm test
cd frontend && npm run e2e               # needs the API and worker running, with sample data and DEMO_LOGIN=true
```

## Documents

[Architecture](docs/architecture.md), [ER diagram](docs/database-erd.md), [schema](docs/database-schema.md), [API](docs/api-reference.md), [security](docs/security.md), [AI design](docs/ai-design.md), [deployment](docs/deployment.md), [user guide](docs/user-guide.md), [design system](design-system/supportiq/IMPLEMENTATION.md)
