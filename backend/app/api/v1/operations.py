"""Customers, incidents, SLA and categories."""
import uuid
from typing import Literal

from fastapi import APIRouter, Query, Response
from sqlalchemy import delete, func, or_, select, update

from app.api.deps import Page, Size, Staff, need
from app.api.v1 import shapes
from app.core.errors import Conflict, Invalid
from app.models import (
    SEVERITIES, BusinessHoliday, BusinessHourInterval, BusinessHours, CsatSurvey, Customer, CustomerContact, Incident, IncidentTicket, Membership,
    SlaPolicy, Team, Ticket, TicketCategory, TicketComment,
)
from app.schemas import CategoryIn, ContactIn, CustomerIn, CustomerPatch, HolidayIn, HoursIn, IncidentCreate, IncidentPatch, LinkIn, PolicyIn, ReasonIn
from app.services import analytics, incidents, reports, sla
from app.services import tickets as svc
from app.services.common import Actor, audit, fetch, like, page_of

router = APIRouter()

# Customers ------------------------------------------------------------------------------------------


def _customer(c: Customer, manager: Membership | None) -> dict:
    return {"id": c.id, "company_name": c.company_name, "industry": c.industry, "account_status": c.account_status, "phone": c.phone, "website": c.website,
            "notes": c.notes, "account_manager": shapes.person(manager), "created_at": c.created_at}


def _manager(a: Actor, id_: uuid.UUID | None) -> None:
    if id_ and fetch(a.db, Membership, id_, "person").role == "requester":
        raise Invalid("The account manager must be on your team.")


@router.get("/customers", tags=["Customers"])
def customers(a: need("customer.view"), q: str | None = Query(None, max_length=200), status: Literal["active", "at_risk", "inactive"] | None = None,
              industry: str | None = None, page: Page = 1, page_size: Size = 25):
    s = select(Customer).order_by(Customer.company_name)
    if q:
        hit = select(CustomerContact.customer_id).where(or_(CustomerContact.name.ilike(like(q)), CustomerContact.email.ilike(like(q))))
        s = s.where(or_(Customer.company_name.ilike(like(q)), Customer.id.in_(hit)))
    s = s.where(Customer.account_status == status) if status else s
    s = s.where(Customer.industry == industry) if industry else s
    r = page_of(a.db, s, page, page_size)
    ids = [c.id for c in r["items"]]
    open_ = dict(a.db.execute(select(Ticket.customer_id, func.count()).where(Ticket.customer_id.in_(ids), Ticket.status.in_(svc.OPEN), Ticket.archived_at.is_(None)).group_by(Ticket.customer_id)).all())
    managers = {m.id: m for m in a.db.scalars(select(Membership).where(Membership.id.in_([c.account_manager_membership_id for c in r["items"]])))}
    primary = {c.customer_id: c for c in a.db.scalars(select(CustomerContact).where(CustomerContact.customer_id.in_(ids)).order_by(CustomerContact.is_primary))}
    return r | {"items": [_customer(c, managers.get(c.account_manager_membership_id)) | {"open_tickets": open_.get(c.id, 0), "contact": c.id in primary and
                          {"name": primary[c.id].name, "email": primary[c.id].email} or None} for c in r["items"]],
                "industries": [i for i in a.db.scalars(select(Customer.industry).distinct().order_by(Customer.industry)) if i]}


@router.post("/customers", status_code=201, tags=["Customers"])
def create_customer(body: CustomerIn, a: need("customer.manage")):
    _manager(a, body.account_manager_membership_id)
    c = Customer(id=uuid.uuid4(), organization_id=a.org, **body.model_dump())
    a.db.add(c)
    a.db.flush()
    audit(a, "customer.create", "customer", c.id, name=c.company_name)
    return {"id": c.id}


@router.get("/customers/{id}", tags=["Customers"])
def customer(id: uuid.UUID, a: need("customer.view")):
    c = fetch(a.db, Customer, id, "customer")
    m = a.db.get(Membership, c.account_manager_membership_id) if c.account_manager_membership_id else None
    x = a.db.execute(select(func.count(), func.count().filter(Ticket.status.in_(svc.OPEN)), func.avg(func.extract("epoch", Ticket.resolved_at - Ticket.created_at)))
                     .where(Ticket.customer_id == id, Ticket.archived_at.is_(None))).one()
    rating = a.db.execute(select(func.avg(CsatSurvey.rating), func.count(CsatSurvey.rating)).join(Ticket, Ticket.id == CsatSurvey.ticket_id).where(Ticket.customer_id == id)).one()
    open_incidents = a.db.scalars(select(Incident).where(Incident.status.not_in(("resolved", "closed")), Incident.id.in_(
        select(IncidentTicket.incident_id).join(Ticket, Ticket.id == IncidentTicket.ticket_id).where(Ticket.customer_id == id)))).unique()
    contacts = a.db.scalars(select(CustomerContact).where(CustomerContact.customer_id == id).order_by(CustomerContact.is_primary.desc(), CustomerContact.name))
    return _customer(c, m) | {
        "metrics": {"total": x[0], "open": x[1], "avg_resolution_seconds": analytics.f(x[2]), "csat": analytics.f(rating[0]), "csat_count": rating[1]},
        "contacts": [{"id": k.id, "name": k.name, "email": k.email, "phone": k.phone, "designation": k.designation, "is_primary": k.is_primary, "has_portal": k.membership_id is not None} for k in contacts],
        "incidents": [shapes.incident(a, i) for i in open_incidents]}


@router.patch("/customers/{id}", tags=["Customers"])
def edit_customer(id: uuid.UUID, body: CustomerPatch, a: need("customer.manage")):
    c = fetch(a.db, Customer, id, "customer")
    data = body.model_dump(exclude_unset=True)
    _manager(a, data.get("account_manager_membership_id"))
    for k, v in data.items():
        if v is None and k in ("company_name", "account_status"):
            continue
        setattr(c, k, v)
    audit(a, "customer.update", "customer", id, fields=sorted(data))
    return {"id": id}


@router.get("/customers/{id}/tickets", tags=["Customers"])
def customer_tickets(id: uuid.UUID, a: need("customer.view"), page: Page = 1, page_size: Size = 25):
    fetch(a.db, Customer, id, "customer")
    r = page_of(a.db, svc.visible(a).where(Ticket.customer_id == id).order_by(Ticket.created_at.desc()).options(*svc.LOADS), page, page_size, unique=True)
    return r | {"items": [shapes.ticket_row(a, t) for t in r["items"]]}


@router.get("/customers/{id}/activity", tags=["Customers"])
def customer_activity(id: uuid.UUID, a: need("customer.view")):
    fetch(a.db, Customer, id, "customer")
    mine = svc.visible(a).where(Ticket.customer_id == id).with_only_columns(Ticket.id)
    out = [{"at": c.created_at, "kind": "reply", "text": c.content[:200], "by": c.author.user.full_name, "ticket_id": c.ticket_id}
           for c in a.db.scalars(select(TicketComment).where(TicketComment.ticket_id.in_(mine), TicketComment.visibility == "public").order_by(TicketComment.created_at.desc()).limit(20))]
    out += [{"at": t.created_at, "kind": "ticket", "text": t.subject, "by": None, "ticket_id": t.id} for t in a.db.scalars(select(Ticket).where(Ticket.id.in_(mine)).order_by(Ticket.created_at.desc()).limit(20))]
    out += [{"at": s.submitted_at, "kind": "rating", "text": f"Rated {s.rating} of 5" + (f": {s.feedback}" if s.feedback else ""), "by": None, "ticket_id": s.ticket_id}
            for s in a.db.scalars(select(CsatSurvey).where(CsatSurvey.ticket_id.in_(mine), CsatSurvey.rating.is_not(None)).order_by(CsatSurvey.submitted_at.desc()).limit(20))]
    return {"items": sorted(out, key=lambda x: x["at"], reverse=True)[:25]}


@router.post("/customers/{id}/contacts", status_code=201, tags=["Customers"])
def add_contact(id: uuid.UUID, body: ContactIn, a: need("customer.manage")):
    fetch(a.db, Customer, id, "customer")
    if body.is_primary:
        a.db.execute(update(CustomerContact).where(CustomerContact.customer_id == id).values(is_primary=False))
    c = CustomerContact(id=uuid.uuid4(), organization_id=a.org, customer_id=id, **body.model_dump())
    a.db.add(c)
    a.db.flush()
    return {"id": c.id}


@router.delete("/customers/{id}/contacts/{contact_id}", status_code=204, tags=["Customers"])
def remove_contact(id: uuid.UUID, contact_id: uuid.UUID, a: need("customer.manage")):
    c = fetch(a.db, CustomerContact, contact_id, "contact")
    if c.customer_id != id:
        raise Invalid("This contact belongs to another customer.")
    if c.membership_id:
        raise Conflict("This contact has a portal account. Deactivate the account under User management first.")
    a.db.delete(c)


# Incidents ----------------------------------------------------------------------------------------------

@router.get("/incidents", tags=["Incidents"])
def list_incidents(a: need("incident.view"), active: bool | None = None, severity: Literal[SEVERITIES] | None = None, page: Page = 1, page_size: Size = 25):
    s = select(Incident)
    if active is not None:
        s = s.where(Incident.status.not_in(("resolved", "closed")) if active else Incident.status.in_(("resolved", "closed")))
    s = s.where(Incident.severity == severity) if severity else s
    r = page_of(a.db, s.order_by(Incident.status.in_(("resolved", "closed")), Incident.severity, Incident.detected_at.desc()), page, page_size)
    return r | {"items": [shapes.incident(a, i) for i in r["items"]]}


@router.post("/incidents", status_code=201, tags=["Incidents"])
def create_incident(body: IncidentCreate, a: need("incident.manage")):
    return shapes.incident(a, incidents.create(a, body.model_dump()))


def _incident(a: Actor, i: Incident) -> dict:
    a.db.flush()
    a.db.expire(i)
    who = {}
    rows = incidents.updates(a, i)
    for m in a.db.scalars(select(Membership).where(Membership.id.in_({u.actor_membership_id for u in rows if u.actor_membership_id}))):
        who[m.id] = m.user.full_name
    return shapes.incident(a, i) | {"description": i.description, "root_cause": i.root_cause, "resolution_notes": i.resolution_notes, "allowed_statuses": incidents.allowed(i.status),
                                    "can_manage": a.can("incident.manage"), "tickets": [shapes.ticket_row(a, t) for t in incidents.linked(a, i)],
                                    "timeline": [{"id": u.id, "kind": u.kind, "message": u.message, "by": who.get(u.actor_membership_id), "at": u.created_at} for u in rows]}


@router.get("/incidents/{id}", tags=["Incidents"])
def get_incident(id: uuid.UUID, a: need("incident.view")):
    return _incident(a, fetch(a.db, Incident, id, "incident"))


@router.patch("/incidents/{id}", tags=["Incidents"])
def patch_incident(id: uuid.UUID, body: IncidentPatch, a: need("incident.manage")):
    return _incident(a, incidents.update(a, fetch(a.db, Incident, id, "incident"), body.model_dump(exclude_unset=True)))


@router.post("/incidents/{id}/escalate", tags=["Incidents"])
def escalate_incident(id: uuid.UUID, body: ReasonIn, a: need("incident.view")):
    return _incident(a, incidents.escalate(a, fetch(a.db, Incident, id, "incident"), body.reason))


@router.post("/incidents/{id}/resolve", tags=["Incidents"])
def resolve_incident(id: uuid.UUID, body: ReasonIn, a: need("incident.manage")):
    return _incident(a, incidents.update(a, fetch(a.db, Incident, id, "incident"), {"resolution_notes": body.reason, "status": "resolved"}))


@router.post("/incidents/{id}/updates", status_code=201, tags=["Incidents"])
def note_incident(id: uuid.UUID, body: ReasonIn, a: need("incident.manage")):
    i = fetch(a.db, Incident, id, "incident")
    incidents.log(a, i, "note", body.reason)
    return _incident(a, i)


@router.post("/incidents/{id}/tickets", status_code=201, tags=["Incidents"])
def link_incident(id: uuid.UUID, body: LinkIn, a: need("incident.manage")):
    i = fetch(a.db, Incident, id, "incident")
    incidents.link(a, i, body.ticket_id)
    return _incident(a, i)


@router.get("/incidents/{id}/report.pdf", tags=["Incidents"])
def incident_report(id: uuid.UUID, a: need("incident.view")):
    i = fetch(a.db, Incident, id, "incident")
    return Response(reports.incident_pdf(a.organization, _incident(a, i)), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{incidents.ref(i)}-report.pdf"'})


# SLA ----------------------------------------------------------------------------------------------------------

def _policy(p: SlaPolicy) -> dict:
    return {k: getattr(p, k) for k in ("id", "name", "description", "business_hours_id", "priority_targets", "pause_statuses", "escalation_rules", "is_default", "is_active")}


def _check_policy(a: Actor, body: PolicyIn) -> dict:
    if body.business_hours_id:
        fetch(a.db, BusinessHours, body.business_hours_id, "schedule")
    if body.is_default and not body.is_active:
        raise Invalid("The default policy must be active.")
    if body.is_default:
        a.db.execute(update(SlaPolicy).values(is_default=False))
    return body.model_dump(mode="json") | {"business_hours_id": body.business_hours_id}


@router.get("/sla/policies", tags=["SLA"])
def policies(a: need("sla.view")):
    return {"items": [_policy(p) for p in a.db.scalars(select(SlaPolicy).order_by(SlaPolicy.is_default.desc(), SlaPolicy.name))]}


@router.post("/sla/policies", status_code=201, tags=["SLA"])
def create_policy(body: PolicyIn, a: need("sla.manage")):
    p = SlaPolicy(id=uuid.uuid4(), organization_id=a.org, **_check_policy(a, body))
    a.db.add(p)
    a.db.flush()
    audit(a, "sla.policy_create", "sla_policy", p.id)
    return _policy(p)


@router.patch("/sla/policies/{id}", tags=["SLA"])
def edit_policy(id: uuid.UUID, body: PolicyIn, a: need("sla.manage")):
    """New targets apply to new tickets. Running clocks keep the promise they started with."""
    p = fetch(a.db, SlaPolicy, id, "policy")
    if p.is_default and not body.is_default:
        raise Conflict("Make another policy the default first.")
    for k, v in _check_policy(a, body).items():
        setattr(p, k, v)
    a.db.flush()
    audit(a, "sla.policy_update", "sla_policy", id)
    return _policy(p)


@router.get("/sla/tickets/{ticket_id}", tags=["SLA"])
def ticket_sla(ticket_id: uuid.UUID, a: Staff):
    return {"clocks": [sla.view(a.db, c) for c in svc.get(a, ticket_id).clocks]}


@router.get("/sla/hours", tags=["SLA"])
def hours(a: need("sla.view")):
    return {"items": [{"id": h.id, "name": h.name, "timezone": h.timezone, "is_default": h.is_default, "intervals": sorted(
        ({"weekday": i.weekday, "start_time": f"{i.start_time:%H:%M}", "end_time": f"{i.end_time:%H:%M}"} for i in h.intervals), key=lambda i: (i["weekday"], i["start_time"]))}
        for h in a.db.scalars(select(BusinessHours).order_by(BusinessHours.name))],
        "holidays": [{"id": h.id, "name": h.name, "holiday_date": h.holiday_date} for h in a.db.scalars(select(BusinessHoliday).order_by(BusinessHoliday.holiday_date))]}


@router.post("/sla/hours", status_code=201, tags=["SLA"])
def create_hours(body: HoursIn, a: need("sla.manage")):
    h = BusinessHours(id=uuid.uuid4(), organization_id=a.org, name=body.name, timezone=body.timezone)
    a.db.add(h)
    a.db.flush()
    _intervals(a, h, body)
    return {"id": h.id}


def _intervals(a: Actor, h: BusinessHours, body: HoursIn) -> None:
    a.db.execute(delete(BusinessHourInterval).where(BusinessHourInterval.business_hours_id == h.id))
    a.db.add_all(BusinessHourInterval(organization_id=a.org, business_hours_id=h.id, **i.model_dump()) for i in body.intervals)
    a.db.flush()
    audit(a, "sla.hours_update", "business_hours", h.id)


@router.put("/sla/hours/{id}", tags=["SLA"])
def edit_hours(id: uuid.UUID, body: HoursIn, a: need("sla.manage")):
    h = fetch(a.db, BusinessHours, id, "schedule")
    h.name, h.timezone = body.name, body.timezone
    _intervals(a, h, body)
    return {"id": id}


@router.post("/sla/holidays", status_code=201, tags=["SLA"])
def add_holiday(body: HolidayIn, a: need("sla.manage")):
    h = BusinessHoliday(id=uuid.uuid4(), organization_id=a.org, **body.model_dump())
    a.db.add(h)
    a.db.flush()
    return {"id": h.id}


@router.delete("/sla/holidays/{id}", status_code=204, tags=["SLA"])
def remove_holiday(id: uuid.UUID, a: need("sla.manage")):
    a.db.delete(fetch(a.db, BusinessHoliday, id, "holiday"))


# Categories -----------------------------------------------------------------------------------------------------

@router.post("/categories", status_code=201, tags=["Settings"])
def create_category(body: CategoryIn, a: need("org.manage")):
    c = TicketCategory(id=uuid.uuid4(), organization_id=a.org, **_check_category(a, body, None))
    a.db.add(c)
    a.db.flush()
    return {"id": c.id}


@router.put("/categories/{id}", tags=["Settings"])
def edit_category(id: uuid.UUID, body: CategoryIn, a: need("org.manage")):
    c = fetch(a.db, TicketCategory, id, "category")
    for k, v in _check_category(a, body, id).items():
        setattr(c, k, v)
    return {"id": id}


def _check_category(a: Actor, body: CategoryIn, id_: uuid.UUID | None) -> dict:
    if body.default_team_id:
        fetch(a.db, Team, body.default_team_id, "team")
    parent, seen = body.parent_category_id, {id_}
    while parent:
        if parent in seen:
            raise Invalid("A category cannot be inside itself.")
        seen.add(parent)
        parent = fetch(a.db, TicketCategory, parent, "category").parent_category_id
    return body.model_dump()


