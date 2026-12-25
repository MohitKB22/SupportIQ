import uuid

import pytest
from conftest import PW, Client
from sqlalchemy import text

from app.db.session import system_session
from app.main import app


def fresh():
    c = Client(app)
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    c.ok("POST", "/auth/register", {"full_name": "New Person", "email": email.upper(), "password": PW, "organization_name": "Fresh Org"})
    return c, email


def test_register_creates_a_working_organization():
    c, email = fresh()
    me = c.ok("GET", "/auth/me")
    assert me["user"]["email"] == email and me["membership"]["role"] == "owner"
    assert c.ok("POST", "/tickets", {"subject": "First ticket", "description": "Hello"})["sla"]


def test_login_logout_and_wrong_password():
    c, email = fresh()
    c.ok("POST", "/auth/logout")
    c.fails("GET", "/auth/me", 401)
    c.fails("POST", "/auth/login", 401, {"email": email, "password": "wrong"})
    unknown = c.fails("POST", "/auth/login", 401, {"email": "nobody@example.com", "password": "wrong"})
    assert "not correct" in unknown["message"]
    c.ok("POST", "/auth/login", {"email": email, "password": PW})
    c.ok("GET", "/auth/me")


def test_weak_password_names_the_field():
    e = Client(app).fails("POST", "/auth/register", 422, {"full_name": "A B", "email": "weak@example.com", "password": "short", "organization_name": "Org"})
    assert "password" in e["fields"]


def test_cookies_are_http_only():
    r = Client(app).request("POST", "/auth/register", json={"full_name": "Cookie Check", "email": f"{uuid.uuid4().hex}@example.com", "password": PW, "organization_name": "Org"})
    cookies = r.headers.get_list("set-cookie")
    assert all("httponly" in c.lower() for c in cookies if not c.startswith("siq_csrf"))
    assert all("samesite=lax" in c.lower() for c in cookies)


def test_changes_need_the_csrf_header(org):
    r = org.owner.request("POST", "/tickets", json={"subject": "Forged", "description": "x"}, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"


def test_refresh_rotates_and_reuse_ends_the_session():
    c, _ = fresh()
    old = c.cookies.get("siq_refresh", path="/api/v1/auth")
    c.ok("POST", "/auth/refresh")
    new = c.cookies.get("siq_refresh", path="/api/v1/auth")
    assert new != old
    with system_session() as db:  # move the first use outside the grace period for two tabs
        db.execute(text("UPDATE refresh_tokens SET used_at = now() - interval '1 minute' WHERE used_at IS NOT NULL"))
        db.commit()
    c.cookies.set("siq_refresh", old, domain="testserver.local", path="/api/v1/auth")
    c.fails("POST", "/auth/refresh", 401)
    c.cookies.set("siq_refresh", new, domain="testserver.local", path="/api/v1/auth")
    c.fails("POST", "/auth/refresh", 401)  # the stolen session is dead for everyone


def test_password_reset_works_once(monkeypatch):
    c, email = fresh()
    sent = []
    monkeypatch.setattr("app.api.v1.auth.enqueue", lambda task, *a: sent.append(a))
    known = c.ok("POST", "/auth/forgot-password", {"email": email})
    assert known == c.ok("POST", "/auth/forgot-password", {"email": "nobody@example.com"}) and len(sent) == 1
    token = sent[0][2].split("token=")[1]
    c.ok("POST", "/auth/reset-password", {"token": token, "password": "Another-pass-1"})
    c.fails("POST", "/auth/reset-password", 409, {"token": token, "password": "Another-pass-2"})
    c.fails("POST", "/auth/refresh", 401)
    c.ok("POST", "/auth/login", {"email": email, "password": "Another-pass-1"})


def test_login_is_rate_limited(monkeypatch):
    from app.core import redis as limits
    monkeypatch.setattr(limits.time, "time", lambda now=limits.time.time(): now)  # the limit counts per clock minute
    c = Client(app)
    codes = [c.request("POST", "/auth/login", json={"email": "target@example.com", "password": "x"}).status_code for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[8:] == [429, 429]


def test_tampered_token_is_refused():
    c, _ = fresh()
    c.cookies.clear()
    c.cookies.set("siq_access", "eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0.")
    c.fails("GET", "/auth/me", 401)


def test_platform_admin_only(org):
    org.owner.fails("GET", "/organizations", 403)
    c, email = fresh()
    with system_session() as db:
        db.execute(text("UPDATE users SET is_platform_admin = true WHERE email = :e"), {"e": email})
        db.commit()
    made = c.ok("POST", "/organizations", {"name": "Made By Platform", "timezone": "UTC", "owner_email": email})
    assert any(o["id"] == made["id"] for o in c.ok("GET", "/organizations")["items"])


def test_suspended_organization_is_locked_out():
    c, email = fresh()
    admin, a_mail = fresh()
    with system_session() as db:
        db.execute(text("UPDATE users SET is_platform_admin = true WHERE email = :e"), {"e": a_mail})
        db.commit()
    id_ = c.ok("GET", "/auth/me")["organization"]["id"]
    admin.ok("POST", f"/organizations/{id_}/status", {"status": "suspended"})
    assert c.fails("GET", "/tickets", 403)["code"] == "organization_suspended"
    admin.ok("POST", f"/organizations/{id_}/status", {"status": "active"})
    c.ok("GET", "/tickets")


def test_invite_cannot_take_over_an_existing_account(org):
    victim, email = fresh()
    r = org.owner.ok("POST", "/agents/invite", {"full_name": "Victim", "email": email, "role": "agent"})
    token = r["invite_link"].split("token=")[1]
    Client(app).fails("POST", "/auth/accept-invite", 401, {"token": token, "full_name": "X Y", "password": "Attacker-pass-1"})
    c = Client(app)
    c.ok("POST", "/auth/accept-invite", {"token": token, "full_name": "X Y", "password": PW})
    assert len(c.ok("GET", "/auth/me")["organizations"]) == 2
    c.ok("POST", "/auth/switch-organization", {"organization_id": org.id})
    assert c.ok("GET", "/auth/me")["membership"]["role"] == "agent"


def test_health_and_ready():
    c = Client(app)
    assert c.ok("GET", "/health")["status"] == "ok"
    assert c.ok("GET", "/ready")["checks"] == {"database": "ok", "redis": "ok"}


def test_demo_login_is_off_unless_enabled(monkeypatch):
    """Role sign-in needs no password, so it must not exist by default and must stop a production start."""
    from pydantic import ValidationError

    from app.core.config import Settings, settings

    anon = Client(app)
    assert anon.ok("GET", "/auth/demo") == {"enabled": False}
    anon.fails("POST", "/auth/demo", 404, {"role": "admin"})
    monkeypatch.setattr(settings, "DEMO_LOGIN", True)
    anon.fails("POST", "/auth/demo", 404, {"role": "admin"})  # no sample data here
    anon.fails("POST", "/auth/demo", 422, {"role": "owner@somewhere.example"})
    strong = {"JWT_SECRET_KEY": "x" * 40, "FRONTEND_URL": "https://example.com"}
    with pytest.raises(ValidationError, match="DEMO_LOGIN"):
        Settings(APP_ENV="production", DEMO_LOGIN=True, **strong)
    assert Settings(APP_ENV="demo", DEMO_LOGIN=True, **strong).is_production  # strict cookies there too
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(APP_ENV="demo", DEMO_LOGIN=True, JWT_SECRET_KEY="short", FRONTEND_URL="https://example.com")
