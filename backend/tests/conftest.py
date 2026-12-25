import os

os.environ.update(APP_ENV="test", TASKS_EAGER="true", STORAGE_LOCAL_PATH="/tmp/siq-test-files", AI_PROVIDER="local", EMBEDDING_MODEL="local-hash", LOG_LEVEL="ERROR", SMTP_HOST="", FRONTEND_URL="http://localhost:5173",
                  DATABASE_URL=os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://supportiq:supportiq@localhost:5432/supportiq_test"), REDIS_URL=os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/9"))

import uuid  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.redis import client as redis  # noqa: E402
from app.db.session import system_session, tenant_session  # noqa: E402
from app.main import app  # noqa: E402

PW = "Correct-horse-9"


@pytest.fixture(scope="session", autouse=True)
def database():
    """Every run migrates down to nothing and up again, so the migrations are tested too."""
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def clean():
    redis.flushdb()
    yield
    from app.ai.provider import set_provider
    set_provider(None)


class Client(TestClient):
    """A browser: keeps cookies and sends the CSRF header."""
    me: dict

    def request(self, method, url, **kw):
        url = str(url)
        if url.startswith("/") and not url.startswith(("/health", "/ready", "/ws", "/api")):
            url = "/api/v1" + url
        if self.cookies.get("siq_csrf") and "headers" not in kw:
            kw["headers"] = {"X-CSRF-Token": self.cookies.get("siq_csrf")}
        return super().request(method, url, **kw)

    def ok(self, method, url, body=None, status=None, **kw):
        r = self.request(method, url, **({"json": body} if body is not None else {}), **kw)
        assert r.status_code == status if status else r.status_code < 300, f"{method} {url}: {r.status_code} {r.text[:500]}"
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r

    def fails(self, method, url, status, body=None, **kw):
        r = self.request(method, url, **({"json": body} if body is not None else {}), **kw)
        assert r.status_code == status, f"{method} {url}: expected {status}, got {r.status_code} {r.text[:400]}"
        return r.json()["error"]


class Org:
    """An organization with one person in each role, a customer with a portal account, and a team."""
    def __init__(self):
        self.key = uuid.uuid4().hex[:8]
        self.owner = Client(app)
        self.owner.ok("POST", "/auth/register", {"full_name": "Olive Owner", "email": f"owner-{self.key}@example.com", "password": PW, "organization_name": f"Org {self.key}", "timezone": "Asia/Kolkata"})
        self.owner.me = self.owner.ok("GET", "/auth/me")
        self.id = self.owner.me["organization"]["id"]
        self.owner.ok("PUT", "/billing", {"plan": "enterprise"})
        opts = self.owner.ok("GET", "/options")
        self.team = opts["teams"][0]["id"]
        self.categories = {c["name"]: c["id"] for c in opts["categories"]}
        self.other_team = self.owner.ok("POST", "/teams", {"name": "Second team"})["id"]
        self.admin = self.join("admin")
        self.manager = self.join("manager", [self.team])
        self.agent = self.join("agent", [self.team])
        self.agent2 = self.join("agent", [self.other_team])
        self.customer = self.owner.ok("POST", "/customers", {"company_name": "Acme Ltd"})["id"]
        self.contact, self.requester = self.portal("req1")
        self.contact2, self.requester2 = self.portal("req2")

    def join(self, role, teams=(), email=None, contact=None):
        email = email or f"{role}-{uuid.uuid4().hex[:6]}@example.com"
        r = self.owner.ok("POST", "/agents/invite", {"full_name": f"{role.title()} {email[:12]}", "email": email, "role": role, "team_ids": list(teams), "contact_id": contact})
        c = Client(app)
        c.ok("POST", "/auth/accept-invite", {"token": r["invite_link"].split("token=")[1], "full_name": f"{role.title()} {email.split('@')[0]}", "password": PW})
        c.me = c.ok("GET", "/auth/me")
        c.id = c.me["membership"]["id"]
        c.email = email
        return c

    def portal(self, name):
        email = f"{name}-{self.key}@customer.example.com"
        contact = self.owner.ok("POST", f"/customers/{self.customer}/contacts", {"name": f"Contact {name}", "email": email})["id"]
        return contact, self.join("requester", email=email, contact=contact)

    def ticket(self, by=None, **kw):
        body = {"subject": "Laptop screen flickers", "description": "The screen flickers when it is on battery.", **kw}
        return (by or self.owner).ok("POST", "/tickets", body)

    def db(self):
        return tenant_session(uuid.UUID(self.id))


@pytest.fixture(scope="session")
def org(database):
    redis.flushdb()
    return Org()


@pytest.fixture(scope="session")
def rival(database):
    redis.flushdb()
    return Org()


@pytest.fixture
def system():
    with system_session() as db:
        yield db
