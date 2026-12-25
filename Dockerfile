# The public demo: browser app, API, background jobs and a small PostgreSQL that already holds the sample data.
# Nothing in it is kept. Each start moves the sample dates to today and forgets what visitors changed.
# For real use, run docker-compose.yml or see docs/deployment.md.
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-17 postgresql-17-pgvector && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PATH="/usr/lib/postgresql/17/bin:$PATH" PGDATA=/demo/pg PGHOST=/tmp STORAGE_LOCAL_PATH=/demo/files STATIC_DIR=/web \
    DATABASE_URL="postgresql+psycopg://app@/supportiq?host=/tmp" APP_ENV=demo DEMO_LOGIN=true
WORKDIR /srv
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY --from=web /web/dist /web
RUN useradd --system --uid 10001 app && mkdir /demo && chown app /demo
USER app
RUN sh scripts/demo.sh build
EXPOSE 8000
CMD ["sh", "scripts/demo.sh"]
