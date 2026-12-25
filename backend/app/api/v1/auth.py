import secrets
import uuid
from datetime import timedelta

from fastapi import APIRouter, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import ACCESS, CSRF, REFRESH, Claims, Me, SystemDb, check_csrf, client_ip
from app.core.config import settings
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized
from app.core.redis import rate_limit
from app.core.security import hash_password, now, random_token, sha256, sign, verify_password
from app.db.session import after_commit
from app.models import AuditLog, Membership, OneTimeToken, Organization, RefreshToken, User
from app.permissions import permissions_for
from app.schemas import AcceptInvite, ChangePassword, DemoLogin, ForgotPassword, Login, ProfileIn, Register, ResetPassword, SwitchOrg
from app.services.setup import create_organization
from app.workers.queue import enqueue

router = APIRouter(prefix="/auth", tags=["Authentication"])
REFRESH_PATH = "/api/v1/auth"


def log(db: Session, r: Request, action: str, user: User | None, org: uuid.UUID | None = None, **meta) -> None:
    db.add(AuditLog(organization_id=org, actor_user_id=user.id if user else None, action=action, resource_type="session",
                    ip_address=client_ip(r), user_agent=(r.headers.get("user-agent") or "")[:400], log_metadata=meta))


def _cookies(resp: Response, access: str, refresh: str) -> None:
    kw = {"secure": settings.is_production, "samesite": "lax"}
    days = settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 86400
    resp.set_cookie(ACCESS, access, max_age=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60, httponly=True, path="/", **kw)
    resp.set_cookie(REFRESH, refresh, max_age=days, httponly=True, path=REFRESH_PATH, **kw)
    # Readable by our own page only, which must send it back in a header.
    resp.set_cookie(CSRF, secrets.token_urlsafe(24), max_age=days, httponly=False, path="/", **kw)


def _clear(resp: Response) -> None:
    resp.delete_cookie(ACCESS, path="/")
    resp.delete_cookie(REFRESH, path=REFRESH_PATH)
    resp.delete_cookie(CSRF, path="/")


def _start(db: Session, resp: Response, user: User, org: uuid.UUID | None, family: uuid.UUID | None = None) -> None:
    raw, hashed = random_token()
    family = family or uuid.uuid4()
    db.add(RefreshToken(user_id=user.id, organization_id=org, family_id=family, token_hash=hashed,
                        expires_at=now() + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)))
    access = sign("access", timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES), sub=user.id, org=str(org) if org else None, sid=family)
    _cookies(resp, access, raw)


def _memberships(db: Session, user_id: uuid.UUID) -> list[tuple[Membership, Organization]]:
    return list(db.execute(select(Membership, Organization).join(Organization, Organization.id == Membership.organization_id).where(
        Membership.user_id == user_id, Membership.membership_status == "active", Organization.status == "active").order_by(Organization.name)).tuples())


@router.post("/register", status_code=201)
def register(body: Register, r: Request, resp: Response, db: SystemDb):
    """Creates a person and their organization, and signs them in as its owner."""
    rate_limit(f"register:{client_ip(r)}", 10, 3600)
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise Conflict("An account with this email already exists. Sign in instead.")
    u = User(id=uuid.uuid4(), full_name=body.full_name, email=body.email, password_hash=hash_password(body.password), last_login_at=now())
    db.add(u)
    db.flush()
    o = create_organization(db, body.organization_name, body.timezone, u)
    log(db, r, "auth.register", u, o.id)
    _start(db, resp, u, o.id)
    db.commit()
    return {"organization_id": o.id}


@router.post("/login")
def login(body: Login, r: Request, resp: Response, db: SystemDb):
    rate_limit(f"login:{client_ip(r)}", 30, 60)
    rate_limit(f"login:{sha256(body.email)}", 8, 60)
    u = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(body.password, u.password_hash if u else None) or not u.is_active:
        log(db, r, "auth.login_failed", u)
        db.commit()
        raise Unauthorized("The email or password is not correct.")
    orgs = _memberships(db, u.id)
    if not orgs and not u.is_platform_admin:
        raise Forbidden("Your account is not active in any organization. Contact your administrator.")
    org = orgs[0][1].id if orgs else None
    u.last_login_at = now()
    log(db, r, "auth.login", u, org)
    _start(db, resp, u, org)
    db.commit()
    return {"ok": True}


DEMO = {"customer": "meera.kulkarni@sahyadrilogistics.demo", "agent": "sneha.iyer@meridian.demo", "admin": "priya.nair@meridian.demo"}


@router.get("/demo")
def demo_status():
    return {"enabled": settings.DEMO_LOGIN}


@router.post("/demo")
def demo_login(body: DemoLogin, r: Request, resp: Response, db: SystemDb):
    """Enters a sample account by role. It exists only where DEMO_LOGIN is on, and reaches only the three accounts above."""
    if not settings.DEMO_LOGIN:
        raise NotFound("Not found.")
    rate_limit(f"demo:{client_ip(r)}", 30, 60)
    u = db.scalar(select(User).where(User.email == DEMO[body.role], User.is_active))
    orgs = _memberships(db, u.id) if u else []
    if not orgs:
        raise NotFound("The sample data is not loaded yet.")
    u.last_login_at = now()
    log(db, r, "auth.demo_login", u, orgs[0][1].id)
    _start(db, resp, u, orgs[0][1].id)
    db.commit()
    return {"ok": True}


@router.post("/refresh")
def refresh(r: Request, resp: Response, db: SystemDb):
    """Swaps a refresh token for a new one. A token used twice means it was copied, so the whole session ends."""
    check_csrf(r)
    raw = r.cookies.get(REFRESH)
    if not raw:
        raise Unauthorized("Sign in to continue.")
    t = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256(raw)).with_for_update())
    if t is None or t.revoked_at or t.expires_at < now():
        raise Unauthorized("Your session has ended. Sign in again.")
    if t.used_at:
        if now() - t.used_at > timedelta(seconds=10):  # two tabs refreshing together is not theft
            db.execute(update(RefreshToken).where(RefreshToken.family_id == t.family_id).values(revoked_at=now()))
            log(db, r, "auth.refresh_reuse", db.get(User, t.user_id), t.organization_id)
            db.commit()
            raise Unauthorized("Your session has ended. Sign in again.")
    else:
        t.used_at = now()
    u = db.get(User, t.user_id)
    orgs = [o.id for _, o in _memberships(db, u.id)]
    if not u.is_active or not orgs and not u.is_platform_admin:
        raise Unauthorized("Your account is no longer active.")
    _start(db, resp, u, t.organization_id if t.organization_id in orgs else orgs[0] if orgs else None, t.family_id)
    db.commit()
    return {"ok": True}


@router.post("/logout")
def logout(r: Request, resp: Response, db: SystemDb):
    check_csrf(r)
    if raw := r.cookies.get(REFRESH):
        t = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256(raw)))
        if t:
            db.execute(update(RefreshToken).where(RefreshToken.family_id == t.family_id).values(revoked_at=now()))
            db.commit()
    _clear(resp)
    return {"ok": True}


@router.get("/me")
def me(c: Claims, db: SystemDb):
    u = db.get(User, uuid.UUID(c["sub"]))
    if u is None or not u.is_active:
        raise Unauthorized("Your account is no longer active.")
    orgs = _memberships(db, u.id)
    current = next(((m, o) for m, o in orgs if str(o.id) == c.get("org")), None)
    out = {"user": {"id": u.id, "full_name": u.full_name, "email": u.email, "is_platform_admin": u.is_platform_admin},
           "organizations": [{"id": o.id, "name": o.name, "role": m.role} for m, o in orgs], "organization": None, "membership": None, "permissions": []}
    if current:
        m, o = current
        out |= {"organization": {"id": o.id, "name": o.name, "timezone": o.timezone, "logo_url": o.logo_url, "currency": o.settings.get("currency", "USD")},
                "membership": {"id": m.id, "role": m.role}, "permissions": sorted(permissions_for(m.role, o.settings))}
    return out


@router.post("/switch-organization")
def switch(body: SwitchOrg, c: Claims, r: Request, resp: Response, db: SystemDb):
    u = db.get(User, uuid.UUID(c["sub"]))
    if body.organization_id not in [o.id for _, o in _memberships(db, u.id)]:
        raise Forbidden("You are not a member of this organization.")
    db.execute(update(RefreshToken).where(RefreshToken.family_id == uuid.UUID(c["sid"])).values(revoked_at=now()))
    log(db, r, "auth.switch_organization", u, body.organization_id)
    _start(db, resp, u, body.organization_id)
    db.commit()
    return {"ok": True}


@router.post("/ws-ticket")
def ws_ticket(a: Me):
    """A 30-second, single-use pass for opening a WebSocket. Session tokens never appear in a URL."""
    return {"ticket": sign("ws", timedelta(seconds=30), member=a.id, org=a.org)}


def issue_link(db: Session, user: User, purpose: str, hours: int, org: uuid.UUID | None = None) -> str:
    raw, hashed = random_token()
    db.execute(update(OneTimeToken).where(OneTimeToken.user_id == user.id, OneTimeToken.purpose == purpose, OneTimeToken.organization_id == org,
                                          OneTimeToken.used_at.is_(None)).values(used_at=now()))
    db.add(OneTimeToken(user_id=user.id, organization_id=org, purpose=purpose, token_hash=hashed, expires_at=now() + timedelta(hours=hours)))
    path = "reset-password" if purpose == "reset" else "accept-invite"
    return f"{settings.FRONTEND_URL}/{path}?token={raw}"


def _spend(db: Session, raw: str, purpose: str) -> OneTimeToken:
    t = db.scalar(select(OneTimeToken).where(OneTimeToken.token_hash == sha256(raw), OneTimeToken.purpose == purpose).with_for_update())
    if t is None or t.used_at or t.expires_at < now():
        raise Conflict("This link has expired or was already used. Ask for a new one.")
    t.used_at = now()
    return t


@router.post("/forgot-password")
def forgot(body: ForgotPassword, r: Request, db: SystemDb):
    """Always answers the same way, so it cannot be used to find out who has an account."""
    rate_limit(f"forgot:{client_ip(r)}", 10, 3600)
    rate_limit(f"forgot:{sha256(body.email)}", 4, 3600)
    u = db.scalar(select(User).where(User.email == body.email, User.is_active))
    if u:
        link = issue_link(db, u, "reset", 1)
        after_commit(db, lambda: enqueue("send_email", u.email, "Reset your SupportIQ password", f"Open this link within one hour:\n{link}"))
        db.commit()
    return {"message": "If this email has an account, a reset link is on its way."}


@router.post("/reset-password")
def reset(body: ResetPassword, r: Request, db: SystemDb):
    rate_limit(f"reset:{client_ip(r)}", 20, 3600)
    t = _spend(db, body.token, "reset")
    u = db.get(User, t.user_id)
    u.password_hash = hash_password(body.password)
    db.execute(update(RefreshToken).where(RefreshToken.user_id == u.id).values(revoked_at=now()))
    log(db, r, "auth.password_reset", u)
    db.commit()
    return {"ok": True}


@router.post("/accept-invite")
def accept(body: AcceptInvite, r: Request, resp: Response, db: SystemDb):
    """New people set a password. People who already have an account confirm theirs, so an invite cannot take it over."""
    from app.schemas import _password
    rate_limit(f"reset:{client_ip(r)}", 20, 3600)
    t = _spend(db, body.token, "invite")
    u = db.get(User, t.user_id)
    if u.password_hash:
        if not verify_password(body.password, u.password_hash):
            raise Unauthorized("You already have a SupportIQ account. Enter its password.")
    else:
        try:
            u.password_hash = hash_password(_password(body.password))
        except ValueError as e:
            raise Conflict(str(e)) from None
        u.full_name = body.full_name
    u.email_verified_at = u.email_verified_at or now()
    m = db.scalar(select(Membership).where(Membership.user_id == u.id, Membership.organization_id == t.organization_id))
    if m is None or m.membership_status == "inactive":
        raise Conflict("This invitation was withdrawn.")
    m.membership_status, m.joined_at = "active", now()
    log(db, r, "auth.invite_accepted", u, t.organization_id)
    db.flush()
    _start(db, resp, u, t.organization_id)
    db.commit()
    return {"ok": True}


@router.patch("/profile")
def profile(body: ProfileIn, c: Claims, db: SystemDb):
    db.get(User, uuid.UUID(c["sub"])).full_name = body.full_name
    db.commit()
    return {"ok": True}


@router.post("/change-password")
def change_password(body: ChangePassword, c: Claims, r: Request, db: SystemDb):
    rate_limit(f"pw:{c['sub']}", 10, 600)
    u = db.get(User, uuid.UUID(c["sub"]))
    if not verify_password(body.current_password, u.password_hash):
        raise Conflict("Your current password is not correct.")
    u.password_hash = hash_password(body.new_password)
    db.execute(update(RefreshToken).where(RefreshToken.user_id == u.id, RefreshToken.family_id != uuid.UUID(c["sid"])).values(revoked_at=now()))
    log(db, r, "auth.password_changed", u)
    db.commit()
    return {"ok": True}


