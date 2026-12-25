"""Request dependencies: who is calling, in which organization, and what they may do."""
import hmac
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, Unauthorized
from app.core.security import now, sha256, unsign
from app.db.session import system_session, tenant_session
from app.models import ApiToken, Membership, Organization, User
from app.services.common import Actor

ACCESS, REFRESH, CSRF = "siq_access", "siq_refresh", "siq_csrf"


def client_ip(r: Request) -> str:
    # uvicorn --proxy-headers sets this from the trusted proxy only.
    try:
        return str(ip_address(r.client.host)) if r.client else "0.0.0.0"
    except ValueError:  # a unix socket or an in-process client has no address
        return "0.0.0.0"


def check_csrf(r: Request) -> None:
    if r.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie, header = r.cookies.get(CSRF, ""), r.headers.get("x-csrf-token", "")
    if not cookie or not hmac.compare_digest(cookie, header):
        raise Forbidden("Your session could not be verified. Reload the page.", code="csrf")


def claims(r: Request) -> dict:
    token = r.cookies.get(ACCESS)
    if not token:
        raise Unauthorized("Sign in to continue.")
    c = unsign("access", token)
    check_csrf(r)
    return c


Claims = Annotated[dict, Depends(claims)]


def load_actor(db: Session, org: uuid.UUID, *, user: uuid.UUID | None = None, member: uuid.UUID | None = None) -> Actor:
    """Role and status come from the database every time, so removing someone takes effect at once."""
    q = select(Membership).where(Membership.user_id == user if user else Membership.id == member)
    m = db.scalar(q)
    o = db.get(Organization, org)
    if m is None or o is None or m.membership_status != "active" or not m.user.is_active:
        raise Unauthorized("You no longer have access to this organization.")
    if o.status != "active":
        raise Forbidden("This organization is suspended. Contact support.", code="organization_suspended")
    return Actor(db, m, o)


def get_actor(r: Request, c: Claims) -> Iterator[Actor]:
    if not c.get("org"):
        raise Forbidden("Choose an organization first.", code="no_organization")
    org = uuid.UUID(c["org"])
    with tenant_session(org) as db:
        a = load_actor(db, org, user=uuid.UUID(c["sub"]))
        a.ip, a.agent = client_ip(r), r.headers.get("user-agent")
        yield a
        db.commit()


Me = Annotated[Actor, Depends(get_actor, scope="function")]


def need(*permissions: str):
    """Requires every listed permission."""
    def dep(a: Me) -> Actor:
        for p in permissions:
            a.need(p)
        return a
    return Annotated[Actor, Depends(dep, scope="function")]


def staff(a: Me) -> Actor:
    if not a.is_staff:
        raise Forbidden("This area is for the support team.")
    return a


Staff = Annotated[Actor, Depends(staff, scope="function")]


def system_db() -> Iterator[Session]:
    with system_session() as db:
        yield db


SystemDb = Annotated[Session, Depends(system_db, scope="function")]


def platform_admin(c: Claims, db: SystemDb) -> User:
    u = db.get(User, uuid.UUID(c["sub"]))
    if u is None or not u.is_active or not u.is_platform_admin:
        raise Forbidden("Only platform administrators can do this.")
    return u


PlatformAdmin = Annotated[User, Depends(platform_admin, scope="function")]
Page = Annotated[int, Query(ge=1, le=100000)]
Size = Annotated[int, Query(ge=1, le=100)]


@contextmanager
def actor_from_api_token(raw: str) -> Iterator[Actor]:
    if not raw.startswith("siq_"):
        raise Unauthorized("Send a SupportIQ API token.")
    with system_session() as db:
        t = db.scalar(select(ApiToken).where(ApiToken.token_hash == sha256(raw), ApiToken.revoked_at.is_(None)))
        if t is None:
            raise Unauthorized("This API token is not valid.")
        t.last_used_at = now()
        org, member = t.organization_id, t.membership_id
        db.commit()
    with tenant_session(org) as db:
        a = load_actor(db, org, member=member)
        a.via = "mcp"
        yield a
