# Architecture

```mermaid
flowchart LR
  B[Browser: staff app and portal] -->|/api, cookies| A[FastAPI]
  B -->|/ws, single-use pass| A
  M[AI client] -->|MCP, access token| S[MCP server]
  A --> P[(PostgreSQL + pgvector)]
  S --> P
  A -->|jobs, live messages, rate limits| R[(Redis)]
  R --> W[Celery worker]
  T[Celery beat, every minute] --> R
  W --> P
  A -. optional .-> L[Claude or OpenAI]
  W -. optional .-> L
  W -. optional .-> E[SMTP]
```

## Backend

| Folder | Job |
| --- | --- |
| `app/api/v1` | Routes: read the request, check the permission, call a service |
| `app/services` | Business rules and queries. SLA, tickets, incidents, knowledge, analytics |
| `app/ai` | Model adapters, retrieval, the assistant, and its tools |
| `app/automation` | The rule engine |
| `app/workers` | Background and scheduled jobs |
| `app/mcp` | Tools for outside AI clients |
| `app/permissions` | What each role may do |
| `app/db`, `app/models`, `alembic` | Sessions, tables, migrations |

Queries live in the services, not in a separate `repositories/` folder, because each query has one caller and a second layer would only pass it on.

## Decisions

**One database, separated by row-level security.** Each request runs `SET LOCAL ROLE supportiq_app` and sets the current organization. PostgreSQL then hides every other organization's rows, even if a query forgets its filter.

**Changes and their side effects are one transaction.** A ticket change writes the ticket, its history, its SLA clocks and its notifications together. Jobs and live messages go out only after the commit.

**SLA time is computed in one place.** `due = start + target + paused time`, counted in the policy's working hours. The browser shows what the server says and asks again every minute. A scheduled job records misses and sends warnings.

**Rules cannot loop.** An action done by a rule never starts another rule, and an idempotency key stops the same rule running twice for the same event.

**Live updates only say that something changed.** The browser then reloads through the normal API, so a socket can never show data the person may not see.

## Frontend

`src/pages` has one file per area, loaded when opened. `src/components/ui` holds the shared controls. TanStack Query holds server data. Filters live in the address, so a view can be shared. `src/components/layout/nav.ts` is the single list of what appears in the sidebar and in Settings.
