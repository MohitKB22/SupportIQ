import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api.v1 import auth, intelligence, operations, people, tickets, workspace
from app.core import errors
from app.core.config import settings
from app.core.logging import configure
from app.core.redis import client
from app.db.session import engine

configure(settings.LOG_LEVEL)
log = logging.getLogger("supportiq.http")


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    engine.dispose()


app = FastAPI(title="SupportIQ API", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None,
              description="IT service management. Browser sessions use HttpOnly cookies; send the value of the `siq_csrf` cookie in `X-CSRF-Token` for every change.")
errors.install(app)


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid, start = uuid.uuid4().hex[:12], time.perf_counter()
    r = await call_next(request)
    r.headers.update({"X-Request-ID": rid, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin"})
    if request.url.path.startswith("/api/v1"):
        r.headers.setdefault("Cache-Control", "no-store")
    if settings.is_production:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path not in ("/health", "/ready"):
        log.info("request", extra={"id": rid, "method": request.method, "path": request.url.path, "status": r.status_code, "ms": round((time.perf_counter() - start) * 1000)})
    return r


app.add_middleware(CORSMiddleware, allow_origins=[settings.FRONTEND_URL], allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token"])
for r in (auth, tickets, people, operations, intelligence, workspace):
    app.include_router(r.router, prefix="/api/v1")
app.include_router(workspace.ws)


@app.get("/health", tags=["Health"])
def health():
    """The process is running."""
    return {"status": "ok"}


@app.get("/ready", tags=["Health"])
def ready():
    """The database is reachable and migrated, and Redis answers."""
    checks = {}
    try:
        with engine.connect() as c:
            checks["database"] = "ok" if c.execute(text("SELECT version_num FROM alembic_version")).scalar() else "not migrated"
    except Exception:
        checks["database"] = "unreachable"
    try:
        checks["redis"] = "ok" if client.ping() else "unreachable"
    except Exception:
        checks["redis"] = "unreachable"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ready" if ok else "not ready", "checks": checks}, 200 if ok else 503)


CSP = ("default-src 'self'; font-src 'self' data:; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def serve_browser_app(app: FastAPI, folder: Path) -> None:
    """Added last, so every API route wins. Unknown addresses get index.html, because the browser app has its own routes."""
    app.mount("/assets", StaticFiles(directory=folder / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        if path.split("/")[0] in ("api", "ws"):
            raise errors.NotFound("Not found.")
        file = (folder / path).resolve()
        if path and file.is_file() and file.is_relative_to(folder.resolve()):
            return FileResponse(file)
        return FileResponse(folder / "index.html", headers={"Content-Security-Policy": CSP, "Cache-Control": "no-cache"})


if settings.STATIC_DIR:
    serve_browser_app(app, Path(settings.STATIC_DIR))
