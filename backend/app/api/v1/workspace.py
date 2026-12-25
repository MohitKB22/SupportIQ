"""Dashboard, analytics, notifications, search, settings, integrations, audit, billing, platform and real time."""
import asyncio
import csv
import io
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import redis.asyncio as aredis
from fastapi import APIRouter, Query, Response, WebSocket, WebSocketDisconnect
from sqlalchemy import func, or_, select, update

from app.ai import provider
from app.api.deps import Me, Page, PlatformAdmin, Size, Staff, SystemDb, load_actor, need
from app.api.v1 import shapes
from app.api.v1.tickets import csv_safe
from app.core.config import settings
from app.core.errors import AppError, Conflict, Invalid
from app.core.redis import once
from app.core.security import now, random_token, sha256, unsign
from app.db.session import tenant_session
from app.models import (
    ApiToken, AuditLog, BusinessHours, Customer, CustomerContact, Incident, Membership, Notification, Organization, SlaClock, Tag, Team, Ticket,
    TicketCategory, TicketEvent, User,
)
from app.permissions import STAFF
from app.schemas import Channel, OrgCreate, OrgStatus, OrgUpdate, PlanIn, TokenIn
from app.services import analytics, incidents, knowledge, reports
from app.services import tickets as svc
from app.services.common import Actor, audit, fetch, like, page_of
from app.services.notifications import TYPES
from app.services.setup import PLANS, create_organization

router = APIRouter()
Period = Literal["today", "7d", "30d", "90d", "custom"]


def _range(a: Actor, period: Period, start: date | None, end: date | None, team_id: uuid.UUID | None) -> analytics.Range:
    """Days begin at midnight in the organization's time zone."""
    tz = ZoneInfo(a.organization.timezone)
    today = now().astimezone(tz).date()
    if period == "custom":
        if not start or not end or end < start:
            raise Invalid("Choose a start date and a later end date.")
        if (end - start).days > 1100:
            raise Invalid("Choose a period of three years or less.")
    else:
        end, start = today, today - timedelta(days={"today": 0, "7d": 6, "30d": 29, "90d": 89}[period])
    if team_id:
        fetch(a.db, Team, team_id, "team")
    return analytics.Range(datetime(start.year, start.month, start.day, tzinfo=tz), datetime(end.year, end.month, end.day, tzinfo=tz) + timedelta(days=1), team_id, a.organization.timezone)


# Overview and analytics --------------------------------------------------------------------------------------------

@router.get("/analytics/dashboard", tags=["Analytics"])
def dashboard(a: Staff, period: Period = "30d", start: date | None = None, end: date | None = None, team_id: uuid.UUID | None = None):
    """The overview page. Lists of tickets follow the person's own access; totals are for the organization."""
    r = _range(a, period, start, end, team_id)
    base = svc.visible(a).options(*svc.LOADS)
    base = base.where(Ticket.assigned_team_id == team_id) if team_id else base
    row = lambda q: [shapes.ticket_row(a, t) for t in a.db.scalars(q).unique()]  # noqa: E731
    soon = base.join(SlaClock, SlaClock.ticket_id == Ticket.id).where(SlaClock.metric_type == "resolution", SlaClock.completed_at.is_(None), SlaClock.paused_at.is_(None))
    seen = svc.visible(a).with_only_columns(Ticket.id)
    ev = a.db.execute(select(TicketEvent, Ticket, User.full_name).join(Ticket, Ticket.id == TicketEvent.ticket_id).outerjoin(Membership, Membership.id == TicketEvent.actor_membership_id)
                      .outerjoin(User, User.id == Membership.user_id).where(TicketEvent.ticket_id.in_(seen)).order_by(TicketEvent.created_at.desc()).limit(8))
    s = analytics.sla(a.db, r)
    return {
        "period": {"start": r.start, "end": r.end, "step": analytics.step(r)}, "kpis": analytics.kpis(a.db, r), "volume": analytics.volume(a.db, r),
        "by_priority": analytics.split(a.db, r, "priority"), "by_status": analytics.split(a.db, r, "status"), "by_category": analytics.by_category(a.db, r),
        "sla": {k: s[k] for k in ("compliance", "trend", "by_priority")}, "csat_trend": analytics.customers(a.db, r)["trend"],
        "agents": analytics.agents(a.db, r), "teams": analytics.teams(a.db, r),
        "deadlines": row(soon.order_by(SlaClock.due_at).limit(8)), "mine": row(base.where(Ticket.assigned_agent_membership_id == a.id, Ticket.status.in_(svc.OPEN)).order_by(Ticket.due_at).limit(6)),
        "resolved": row(base.where(Ticket.status.in_(svc.DONE)).order_by(Ticket.resolved_at.desc()).limit(6)),
        "incidents": [shapes.incident(a, i) for i in a.db.scalars(select(Incident).where(Incident.severity.in_(("sev1", "sev2")), Incident.status.not_in(("resolved", "closed"))).order_by(Incident.severity, Incident.detected_at).limit(5))],
        "activity": [{"id": e.id, "type": e.event_type, "ref": svc.ref(t), "ticket_id": t.id, "subject": t.subject, "actor": n, "new": e.new_value, "at": e.created_at} for e, t, n in ev],
        "notifications": [_note(n) for n in a.db.scalars(select(Notification).where(Notification.recipient_membership_id == a.id).order_by(Notification.created_at.desc()).limit(5))]}


def _report(a: Actor, name: str, r: analytics.Range) -> dict:
    if name == "tickets":
        cfg = a.organization.settings
        return analytics.tickets(a.db, r) | {"business": analytics.business(a.db, r, cfg.get("cost_per_hour"), cfg.get("currency", "USD"))}
    if name == "sla":
        return analytics.sla(a.db, r)
    if name == "agents":
        return {"agents": analytics.agents(a.db, r), "teams": analytics.teams(a.db, r)}
    return analytics.customers(a.db, r)


@router.get("/analytics/{name}", tags=["Analytics"])
def report(name: Literal["tickets", "sla", "agents", "customers"], a: need("analytics.view"), period: Period = "30d", start: date | None = None, end: date | None = None,
           team_id: uuid.UUID | None = None):
    return _report(a, name, _range(a, period, start, end, team_id))


@router.get("/sla/analytics", tags=["SLA"])
def sla_report(a: need("analytics.view"), period: Period = "30d", start: date | None = None, end: date | None = None, team_id: uuid.UUID | None = None):
    return _report(a, "sla", _range(a, period, start, end, team_id))


@router.get("/analytics/{name}/export", tags=["Analytics"])
def export(name: Literal["tickets", "sla", "agents", "customers"], format: Literal["csv", "pdf"], a: need("analytics.view"), period: Period = "30d", start: date | None = None,
           end: date | None = None, team_id: uuid.UUID | None = None):
    r = _range(a, period, start, end, team_id)
    d = _report(a, name, r)
    audit(a, "analytics.export", "report", name=name, format=format)
    head = {"Content-Disposition": f'attachment; filename="supportiq-{name}.{format}"'}
    if format == "pdf":
        return Response(reports.analytics_pdf(a.organization, name, r.start, r.end - timedelta(seconds=1), d), media_type="application/pdf", headers=head)
    out = io.StringIO()
    w = csv.writer(out)
    for title, table in reports.tables(name, d):
        w.writerow([title])
        w.writerows([csv_safe(c) for c in line] for line in table)
        w.writerow([])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers=head)


# Notifications ---------------------------------------------------------------------------------------------------------

def _note(n: Notification) -> dict:
    return {"id": n.id, "type": n.notification_type, "title": n.title, "message": n.message, "resource_type": n.resource_type, "resource_id": n.resource_id, "is_read": n.is_read, "created_at": n.created_at}


@router.get("/notifications", tags=["Notifications"])
def notifications(a: Me, type: str | None = None, unread: bool = False, page: Page = 1, page_size: Size = 25):
    s = select(Notification).where(Notification.recipient_membership_id == a.id)
    s = s.where(Notification.notification_type == type) if type else s
    s = s.where(~Notification.is_read) if unread else s
    r = page_of(a.db, s.order_by(Notification.created_at.desc()), page, page_size)
    return r | {"items": [_note(n) for n in r["items"]], "unread": a.db.scalar(select(func.count()).where(Notification.recipient_membership_id == a.id, ~Notification.is_read))}


@router.patch("/notifications/{id}/read", tags=["Notifications"])
def read(id: uuid.UUID, a: Me):
    a.db.execute(update(Notification).where(Notification.id == id, Notification.recipient_membership_id == a.id).values(is_read=True))
    return {"ok": True}


@router.post("/notifications/read-all", tags=["Notifications"])
def read_all(a: Me):
    a.db.execute(update(Notification).where(Notification.recipient_membership_id == a.id, ~Notification.is_read).values(is_read=True))
    return {"ok": True}


EMAIL_DEFAULT = ("sla_breach", "critical_incident", "ticket_reply", "csat_request")
FOR_CUSTOMERS = ("ticket_reply", "ticket_resolved", "csat_request")


@router.get("/notifications/preferences", tags=["Notifications"])
def preferences(a: Me):
    p = a.membership.preferences or {}
    keys = FOR_CUSTOMERS if a.is_requester else [k for k in TYPES if k not in ("ticket_reply", "csat_request")]
    return {"email_configured": bool(settings.SMTP_HOST), "items": [{"type": k, "label": TYPES[k], "app": p.get(k, {}).get("app", True), "email": p.get(k, {}).get("email", k in EMAIL_DEFAULT)} for k in keys]}


@router.put("/notifications/preferences", tags=["Notifications"])
def set_preferences(body: dict[str, Channel], a: Me):
    if set(body) - set(TYPES):
        raise Invalid("Unknown notification type.")
    a.membership.preferences = {**(a.membership.preferences or {}), **{k: v.model_dump() for k, v in body.items()}}
    return {"ok": True}


# Search and lists for forms ----------------------------------------------------------------------------------------------

@router.get("/search", tags=["Search"])
def search(a: Me, q: Annotated[str, Query(min_length=2, max_length=100)]):
    out = {"tickets": [{"id": t.id, "title": t.subject, "sub": f"{svc.ref(t)}, {svc.LABEL[t.status].lower()}"} for t in a.db.scalars(svc.search_filter(svc.visible(a), q).order_by(Ticket.created_at.desc()).limit(6))],
           "articles": [{"id": x.id, "title": x.title, "sub": x.visibility.capitalize()} for x in a.db.scalars(knowledge.search_filter(knowledge.visible(a), q).limit(5))]}
    if a.can("customer.view"):
        hit = select(CustomerContact.customer_id).where(or_(CustomerContact.name.ilike(like(q)), CustomerContact.email.ilike(like(q))))
        out["customers"] = [{"id": c.id, "title": c.company_name, "sub": c.industry or ""} for c in a.db.scalars(select(Customer).where(or_(Customer.company_name.ilike(like(q)), Customer.id.in_(hit))).limit(5))]
    if a.can("incident.view"):
        out["incidents"] = [{"id": i.id, "title": i.title, "sub": incidents.ref(i)} for i in a.db.scalars(select(Incident).where(Incident.title.ilike(like(q))).limit(5))]
    return out


@router.get("/options", tags=["Search"])
def options(a: Me):
    """Names for the choices in forms. Customers get categories only."""
    cats = [{"id": c.id, "name": c.name, "parent_id": c.parent_category_id, "team_id": c.default_team_id, "description": c.description, "is_active": c.is_active}
            for c in a.db.scalars(select(TicketCategory).order_by(TicketCategory.name))]
    if a.is_requester:
        return {"categories": [{"id": c["id"], "name": c["name"]} for c in cats if c["is_active"]]}
    people = a.db.scalars(select(Membership).join(User).where(Membership.role.in_(STAFF), Membership.membership_status == "active").order_by(User.full_name))
    return {"categories": cats, "teams": [{"id": t.id, "name": t.name} for t in a.db.scalars(select(Team).where(Team.is_active).order_by(Team.name))],
            "agents": [shapes.person(m) for m in people], "tags": list(a.db.scalars(select(Tag.name).order_by(Tag.name).limit(200))),
            "customers": [{"id": c.id, "name": c.company_name} for c in a.db.scalars(select(Customer).where(Customer.account_status != "inactive").order_by(Customer.company_name).limit(500))],
            "contacts": [{"id": c.id, "name": c.name, "customer_id": c.customer_id} for c in a.db.scalars(select(CustomerContact).order_by(CustomerContact.name).limit(2000))],
            "hours": [{"id": h.id, "name": h.name} for h in a.db.scalars(select(BusinessHours).order_by(BusinessHours.name))]}


# Settings ------------------------------------------------------------------------------------------------------------------

def _org(o: Organization) -> dict:
    s = o.settings
    return {"id": o.id, "name": o.name, "slug": o.slug, "industry": o.industry, "timezone": o.timezone, "logo_url": o.logo_url, "status": o.status, "plan": s.get("plan", "starter"),
            "reopen_days": s.get("reopen_days", 7), "cost_per_hour": s.get("cost_per_hour"), "currency": s.get("currency", "USD"),
            "ai_auto_apply": s.get("ai_auto_apply", {"enabled": False, "min_confidence": 0.9}), "created_at": o.created_at}


@router.get("/organizations", tags=["Organizations"])
def organizations(u: PlatformAdmin, db: SystemDb):
    """Platform administrators only: every organization with its size."""
    m = dict(db.execute(select(Membership.organization_id, func.count()).group_by(Membership.organization_id)).all())
    t = dict(db.execute(select(Ticket.organization_id, func.count()).group_by(Ticket.organization_id)).all())
    rows = db.scalars(select(Organization).order_by(Organization.created_at)).all()
    return {"items": [_org(o) | {"members": m.get(o.id, 0), "tickets": t.get(o.id, 0)} for o in rows],
            "totals": {"organizations": len(rows), "active": sum(o.status == "active" for o in rows), "users": db.scalar(select(func.count()).select_from(User)), "tickets": sum(t.values())}}


@router.post("/organizations", status_code=201, tags=["Organizations"])
def new_organization(body: OrgCreate, u: PlatformAdmin, db: SystemDb):
    owner = db.scalar(select(User).where(User.email == body.owner_email)) if body.owner_email else None
    if body.owner_email and owner is None:
        raise Invalid("No account uses this email. Ask the owner to register first.")
    o = create_organization(db, body.name, body.timezone, owner, body.industry)
    db.add(AuditLog(organization_id=o.id, actor_user_id=u.id, action="organization.create", resource_type="organization", resource_id=o.id, log_metadata={}))
    db.commit()
    return _org(o)


@router.post("/organizations/{id}/status", tags=["Organizations"])
def organization_status(id: uuid.UUID, body: OrgStatus, u: PlatformAdmin, db: SystemDb):
    o = db.get(Organization, id)
    if o is None:
        raise Invalid("This organization does not exist.")
    o.status = body.status
    db.add(AuditLog(organization_id=id, actor_user_id=u.id, action=f"organization.{body.status}", resource_type="organization", resource_id=id, log_metadata={}))
    db.commit()
    return _org(o)


def _mine(a: Actor, id_: uuid.UUID) -> Organization:
    if id_ != a.org:
        raise Invalid("Switch to this organization first.")
    return a.organization


@router.get("/organizations/{id}", tags=["Organizations"])
def organization(id: uuid.UUID, a: Staff):
    return _org(_mine(a, id))


@router.put("/organizations/{id}", tags=["Organizations"])
def edit_organization(id: uuid.UUID, body: OrgUpdate, a: need("org.manage")):
    o = _mine(a, id)
    data = body.model_dump(exclude_unset=True)
    for k in ("name", "industry", "timezone", "logo_url"):
        if k in data and (data[k] is not None or k in ("industry", "logo_url")):
            setattr(o, k, data[k])
    o.settings = {**o.settings, **{k: data[k] for k in ("reopen_days", "cost_per_hour", "currency", "ai_auto_apply") if k in data and (data[k] is not None or k == "cost_per_hour")}}
    a.db.flush()
    audit(a, "organization.update", "organization", o.id, fields=sorted(data))
    return _org(o)


# Billing: plan and seats. No payment provider is connected. ------------------------------------------------------------------

@router.get("/billing", tags=["Billing"])
def billing(a: need("billing.manage")):
    used = a.db.scalar(select(func.count()).where(Membership.role.in_(STAFF), Membership.membership_status != "inactive"))
    return {"plan": a.organization.settings.get("plan", "starter"), "seats_used": used, "plans": [{"key": k, **v} for k, v in PLANS.items()]}


@router.put("/billing", tags=["Billing"])
def set_plan(body: PlanIn, a: need("billing.manage")):
    limit, used = PLANS[body.plan]["seats"], billing(a)["seats_used"]
    if limit is not None and used > limit:
        raise Conflict(f"This plan has {limit} seats and you use {used}. Deactivate some people first.")
    a.organization.settings = {**a.organization.settings, "plan": body.plan}
    audit(a, "billing.plan", "organization", a.org, plan=body.plan)
    return {"ok": True}


# Integrations and audit ----------------------------------------------------------------------------------------------------------

@router.get("/integrations", tags=["Integrations"])
def integrations(a: need("integration.manage")):
    ai = provider.describe()
    return {"services": [
        {"key": "ai", "name": "AI provider", "connected": ai["is_model"], "detail": f"{ai['provider']}, {ai['model']}" if ai["is_model"] else "Keyword rules are used until ANTHROPIC_API_KEY or OPENAI_API_KEY is set"},
        {"key": "embeddings", "name": "Knowledge search", "connected": ai["embedding_model"] != "local-hash", "detail": ai["embedding_model"] if ai["embedding_model"] != "local-hash" else "Matches words. Set EMBEDDING_MODEL to search by meaning"},
        {"key": "email", "name": "Email", "connected": bool(settings.SMTP_HOST), "detail": settings.SMTP_HOST or "Emails are not sent until SMTP_HOST is set"},
        {"key": "storage", "name": "File storage", "connected": settings.STORAGE_PROVIDER == "s3", "detail": "S3 compatible" if settings.STORAGE_PROVIDER == "s3" else "Files are kept on the server's disk"}],
        "tokens": [{"id": t.id, "name": t.name, "created_at": t.created_at, "last_used_at": t.last_used_at} for t in a.db.scalars(select(ApiToken).where(ApiToken.membership_id == a.id, ApiToken.revoked_at.is_(None)).order_by(ApiToken.created_at.desc()))]}


@router.post("/integrations/tokens", status_code=201, tags=["Integrations"])
def new_token(body: TokenIn, a: need("integration.manage")):
    """Shown once. Only a hash is stored. The token acts with this person's role."""
    raw = "siq_" + random_token()[0]
    t = ApiToken(id=uuid.uuid4(), organization_id=a.org, membership_id=a.id, name=body.name, token_hash=sha256(raw))
    a.db.add(t)
    audit(a, "token.create", "api_token", t.id, name=body.name)
    return {"id": t.id, "token": raw}


@router.delete("/integrations/tokens/{id}", status_code=204, tags=["Integrations"])
def revoke_token(id: uuid.UUID, a: need("integration.manage")):
    t = fetch(a.db, ApiToken, id, "token")
    if t.membership_id != a.id:
        raise Invalid("You can only revoke your own tokens.")
    t.revoked_at = now()
    audit(a, "token.revoke", "api_token", id)


@router.get("/audit-logs", tags=["Audit"])
def audit_logs(a: need("audit.view"), action: str | None = Query(None, max_length=60), page: Page = 1, page_size: Size = 25):
    s = select(AuditLog)
    s = s.where(AuditLog.action.like(action.replace("%", "").replace("_", "\\_") + "%")) if action else s
    r = page_of(a.db, s.order_by(AuditLog.created_at.desc()), page, page_size)
    who = {u.id: u.full_name for u in a.db.scalars(select(User).where(User.id.in_({x.actor_user_id for x in r["items"] if x.actor_user_id})))}
    return r | {"items": [{"id": x.id, "action": x.action, "actor": who.get(x.actor_user_id), "resource_type": x.resource_type, "resource_id": x.resource_id,
                           "ip": str(x.ip_address) if x.ip_address else None, "meta": x.log_metadata, "created_at": x.created_at} for x in r["items"]]}


# Real time -------------------------------------------------------------------------------------------------------------------------

ws = APIRouter()


async def _stream(sock: WebSocket, ticket: str, topic) -> None:
    """Checks the single-use pass and access, then forwards messages until the browser leaves."""
    origin = sock.headers.get("origin")
    own = f"//{sock.headers.get('host')}"  # the browser app may also be served from this address
    if origin and origin != settings.FRONTEND_URL and not origin.endswith(own) and settings.is_production:
        await sock.close(4403)
        return

    def allow() -> tuple[str, bool]:
        c = unsign("ws", ticket)
        if not once(f"ws:{c['jti']}", 60):
            raise AppError("used")
        org = uuid.UUID(c["org"])
        with tenant_session(org) as db:
            a = load_actor(db, org, member=uuid.UUID(c["member"]))
            return topic(a), a.is_requester
    try:
        channel, customer = await asyncio.to_thread(allow)
    except AppError:
        await sock.close(4401)
        return
    await sock.accept()
    r = aredis.from_url(settings.REDIS_URL, decode_responses=True)
    sub = r.pubsub()

    async def forward():
        await sub.subscribe(channel)
        await sock.send_json({"type": "ready"})
        async for m in sub.listen():
            if m["type"] != "message":
                continue
            data = json.loads(m["data"])
            if data.pop("internal", False) and customer:
                continue
            await sock.send_json(data)

    async def until_closed():
        while True:
            await sock.receive_text()

    # Sessions are checked again on every reconnect, at least hourly.
    jobs = [asyncio.create_task(forward()), asyncio.create_task(until_closed()), asyncio.create_task(asyncio.sleep(3600))]
    try:
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await sub.aclose()
        await r.aclose()


@ws.websocket("/ws/notifications")
async def ws_notifications(sock: WebSocket, ticket: str = ""):
    await _stream(sock, ticket, lambda a: f"org:{a.org}:member:{a.id}")


@ws.websocket("/ws/tickets/{ticket_id}")
async def ws_ticket(sock: WebSocket, ticket_id: uuid.UUID, ticket: str = ""):
    await _stream(sock, ticket, lambda a: f"org:{a.org}:ticket:{svc.get(a, ticket_id).id}")

