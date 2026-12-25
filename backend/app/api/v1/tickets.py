import csv
import io
import re
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from sqlalchemy import case, exists, func, select

from app.api.deps import Me, Page, Size, need
from app.api.v1 import shapes
from app.core.errors import AppError, Invalid, NotFound
from app.core.redis import rate_limit
from app.core.security import now
from app.models import CsatSurvey, Membership, Organization, SlaClock, Tag, Ticket, TicketAttachment, TicketComment, TicketEvent, TicketTag
from app.schemas import (
    Assign, BulkIn, CommentIn, CsatIn, LinkIn, MergeIn, Priority, ResolveIn, Status, TicketCreate, TicketUpdate, Type,
)
from app.services import tickets as svc
from app.services.common import Actor, audit, page_of
from app.services.storage import clean_name, inspect, new_key, storage

router = APIRouter(prefix="/tickets", tags=["Tickets"])
View = Literal["all", "mine", "unassigned", "open", "breached", "at_risk", "escalated"]
Sort = Literal["created_at", "-created_at", "updated_at", "-updated_at", "priority", "-priority", "due_at", "-due_at", "status", "ticket_number", "-ticket_number"]
_rank = case({"urgent": 0, "high": 1, "medium": 2, "low": 3}, value=Ticket.priority)
_order = case({s: i for i, s in enumerate(svc.TICKET_ORDER)}, value=Ticket.status)
SORTS = {"created_at": Ticket.created_at, "updated_at": Ticket.updated_at, "priority": _rank, "due_at": Ticket.due_at, "status": _order, "ticket_number": Ticket.ticket_number}


def filtered(a: Actor, q: str | None, view: View, status: list[str] | None, priority: list[str] | None, type_: str | None, category: uuid.UUID | None,
             team: uuid.UUID | None, agent: uuid.UUID | None, customer: uuid.UUID | None, tag: str | None, sort: str):
    s = svc.visible(a)
    if q and q.strip():
        s = svc.search_filter(s, q)
    for col, val in ((Ticket.ticket_type, type_), (Ticket.category_id, category), (Ticket.assigned_team_id, team), (Ticket.assigned_agent_membership_id, agent), (Ticket.customer_id, customer)):
        if val:
            s = s.where(col == val)
    if status:
        s = s.where(Ticket.status.in_(status))
    if priority:
        s = s.where(Ticket.priority.in_(priority))
    if tag:
        s = s.where(exists().where(TicketTag.ticket_id == Ticket.id, TicketTag.tag_id == Tag.id, Tag.name == tag.lower()))
    if view != "all":
        s = s.where(Ticket.status.in_(svc.OPEN))
    if view == "mine":
        s = s.where(Ticket.assigned_agent_membership_id == a.id)
    elif view == "unassigned":
        s = s.where(Ticket.assigned_agent_membership_id.is_(None))
    elif view == "escalated":
        s = s.where(Ticket.is_escalated)
    elif view in ("breached", "at_risk"):
        late = (SlaClock.breached_at.is_not(None)) | (SlaClock.due_at < now())
        cond = late if view == "breached" else SlaClock.warned_at.is_not(None) & ~late
        s = s.where(exists().where(SlaClock.ticket_id == Ticket.id, SlaClock.completed_at.is_(None), SlaClock.paused_at.is_(None), cond))
    col = SORTS[sort.lstrip("-")]
    return s.order_by(col.desc().nulls_last() if sort.startswith("-") else col.asc().nulls_last(), Ticket.id)


@router.get("")
def list_tickets(a: Me, q: str | None = Query(None, max_length=200), view: View = "all", status: Annotated[list[Status] | None, Query()] = None,
                 priority: Annotated[list[Priority] | None, Query()] = None, type: Type | None = None, category_id: uuid.UUID | None = None,
                 team_id: uuid.UUID | None = None, agent_id: uuid.UUID | None = None, customer_id: uuid.UUID | None = None, tag: str | None = None,
                 sort: Sort = "-created_at", page: Page = 1, page_size: Size = 25):
    s = filtered(a, q, view, status, priority, type, category_id, team_id, agent_id, customer_id, tag, sort)
    r = page_of(a.db, s.options(*svc.LOADS), page, page_size, unique=True)
    return r | {"items": [shapes.ticket_row(a, t) for t in r["items"]]}


def csv_safe(v) -> str:
    """Stops a spreadsheet from running a cell that a customer wrote as a formula."""
    s = "" if v is None else str(v)
    return "'" + s if re.match(r"^[=+\-@\t\r]", s) else s


@router.get("/export")
def export(a: need("ticket.export"), q: str | None = None, view: View = "all", status: Annotated[list[Status] | None, Query()] = None,
           priority: Annotated[list[Priority] | None, Query()] = None, type: Type | None = None, category_id: uuid.UUID | None = None,
           team_id: uuid.UUID | None = None, agent_id: uuid.UUID | None = None, customer_id: uuid.UUID | None = None, tag: str | None = None, sort: Sort = "-created_at"):
    s = filtered(a, q, view, status, priority, type, category_id, team_id, agent_id, customer_id, tag, sort).options(*svc.LOADS).limit(10000)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Ticket", "Subject", "Type", "Status", "Priority", "Category", "Team", "Agent", "Customer", "Requester", "Created", "Due", "Resolved"])
    n = 0
    for t in a.db.scalars(s).unique():
        n += 1
        w.writerow([csv_safe(v) for v in (svc.ref(t), t.subject, t.ticket_type, t.status, t.priority, t.category and t.category.name, t.team and t.team.name,
                                         t.agent and t.agent.user.full_name, t.customer and t.customer.company_name,
                                         t.contact.name if t.contact else t.requester and t.requester.user.full_name, t.created_at.isoformat(),
                                         t.due_at and t.due_at.isoformat(), t.resolved_at and t.resolved_at.isoformat())])
    audit(a, "ticket.export", "ticket", rows=n)
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="tickets.csv"'})


@router.get("/counts")
def counts(a: Me):
    base = lambda v: a.db.scalar(select(func.count()).select_from(filtered(a, None, v, *[None] * 8, "created_at").order_by(None).subquery()))  # noqa: E731
    return {v: base(v) for v in ("open", "mine", "unassigned", "breached", "at_risk", "escalated")}


@router.post("", status_code=201)
def create(body: TicketCreate, a: Me):
    if a.is_requester:
        rate_limit(f"new-ticket:{a.id}", 20, 3600)
    t = svc.create(a, body.model_dump())
    return shapes.ticket_full(a, svc.get(a, t.id))


@router.post("/bulk")
def bulk(body: BulkIn, a: need("ticket.update")):
    """Each ticket is changed on its own. One that cannot be changed is reported and does not stop the others."""
    done, failed = 0, []
    for id_ in body.ids:
        try:
            with a.db.begin_nested():
                t = svc.get(a, id_, lock=True)
                if body.priority:
                    svc.update_fields(a, t, {"priority": body.priority})
                if body.add_tag:
                    svc.update_fields(a, t, {"tags": [g.name for g in t.tags] + [body.add_tag]})
                if body.assign:
                    svc.assign(a, t, body.assign.agent_id, body.assign.team_id or t.assigned_team_id)
                if body.status:
                    svc.set_status(a, t, body.status)
            done += 1
        except AppError as e:
            failed.append({"id": id_, "reason": e.message})
    return {"updated": done, "failed": failed}


@router.get("/{id}")
def detail(id: uuid.UUID, a: Me):
    out = shapes.ticket_full(a, svc.get(a, id))
    s = a.db.scalar(select(CsatSurvey).where(CsatSurvey.ticket_id == id))
    return out | {"csat": s and {"rating": s.rating, "feedback": s.feedback, "submitted_at": s.submitted_at}}


@router.patch("/{id}")
def update(id: uuid.UUID, body: TicketUpdate, a: need("ticket.update")):
    t = svc.get(a, id, lock=True)
    data = body.model_dump(exclude_unset=True)
    status = data.pop("status", None)
    if any(data.get(k, 1) is None for k in ("subject", "description", "ticket_type", "priority")):
        raise Invalid("These fields cannot be empty.")
    if "custom_fields" in data:
        data["custom_fields"] = {k: v for k, v in {**t.custom_fields, **(data["custom_fields"] or {})}.items() if v is not None}
    if data:
        svc.update_fields(a, t, data)
    if status:
        svc.set_status(a, t, status)
    return shapes.ticket_full(a, svc.get(a, id))


@router.delete("/{id}", status_code=204)
def archive(id: uuid.UUID, a: need("ticket.delete")):
    """Hides the ticket everywhere. Its history is kept."""
    svc.archive(a, svc.get(a, id, lock=True))


@router.post("/{id}/assign")
def assign(id: uuid.UUID, body: Assign, a: need("ticket.update")):
    svc.assign(a, svc.get(a, id, lock=True), body.agent_id, body.team_id)
    return shapes.ticket_full(a, svc.get(a, id))


def _file(f: TicketAttachment) -> dict:
    return {"id": f.id, "name": f.original_filename, "size": f.file_size_bytes, "content_type": f.content_type}


@router.get("/{id}/comments")
def comments(id: uuid.UUID, a: Me):
    svc.get(a, id)
    q, fq = select(TicketComment).where(TicketComment.ticket_id == id), select(TicketAttachment).where(TicketAttachment.ticket_id == id)
    if a.is_requester:
        q, fq = q.where(TicketComment.visibility == "public"), fq.where(TicketAttachment.visibility == "public")
    files: dict = {}
    for x in a.db.scalars(fq.order_by(TicketAttachment.created_at)):
        files.setdefault(x.comment_id, []).append(_file(x))
    return {"items": [shapes.comment(a, c, files.get(c.id, [])) for c in a.db.scalars(q.order_by(TicketComment.created_at, TicketComment.id))],
            "attachments": files.get(None, [])}


@router.post("/{id}/comments", status_code=201)
def add_comment(id: uuid.UUID, body: CommentIn, a: Me):
    c = svc.comment(a, svc.get(a, id, lock=True), body.content, body.visibility)
    return {"id": c.id, "visibility": c.visibility, "created_at": c.created_at}


@router.post("/{id}/attachments", status_code=201)
def attach(id: uuid.UUID, a: Me, file: Annotated[UploadFile, File()], comment_id: Annotated[uuid.UUID | None, Form()] = None):
    t = svc.get(a, id)
    if not a.is_requester:
        a.need("ticket.update")
    if t.status == "closed":
        raise Invalid("Files cannot be added to a closed ticket.")
    rate_limit(f"upload:{a.id}", 60, 3600)
    visibility = "public"
    if comment_id:
        c = a.db.get(TicketComment, comment_id)
        if c is None or c.ticket_id != t.id or c.author_membership_id != a.id:
            raise Invalid("Files can only be added to your own reply.")
        visibility = c.visibility
    from app.core.config import settings
    data = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    name = clean_name(file.filename)
    mime = inspect(name, data)
    key = new_key(a.org, t.id)
    storage().put(key, data, mime)
    f = TicketAttachment(id=uuid.uuid4(), organization_id=a.org, ticket_id=t.id, comment_id=comment_id, uploaded_by_membership_id=a.id, original_filename=name,
                         storage_key=key, content_type=mime, file_size_bytes=len(data), visibility=visibility)
    a.db.add(f)
    svc.record(a.db, t, a.id, "attachment_added", new={"name": name, "visibility": visibility})
    return _file(f)


@router.get("/{id}/attachments/{file_id}")
def download(id: uuid.UUID, file_id: uuid.UUID, a: Me):
    svc.get(a, id)
    f = a.db.get(TicketAttachment, file_id)
    if f is None or f.ticket_id != id or (a.is_requester and f.visibility != "public"):
        raise NotFound("This file does not exist, or you cannot see it.")
    # Always a download, never shown inline, so an uploaded file cannot run in our origin.
    return Response(storage().get(f.storage_key), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{f.original_filename.encode("ascii", "replace").decode()}"', "X-Content-Type-Options": "nosniff"})


CUSTOMER_EVENTS = ("created", "status_changed", "resolved", "closed", "reopened")


@router.get("/{id}/events")
def events(id: uuid.UUID, a: Me):
    svc.get(a, id)
    q = select(TicketEvent).where(TicketEvent.ticket_id == id).order_by(TicketEvent.created_at, TicketEvent.id)
    if a.is_requester:
        q = q.where(TicketEvent.event_type.in_(CUSTOMER_EVENTS))
        return {"items": [{"id": e.id, "type": e.event_type, "status": (e.new_value or {}).get("status"), "created_at": e.created_at} for e in a.db.scalars(q)]}
    rows = a.db.scalars(q).all()
    who = {m.id: m.user.full_name for m in a.db.scalars(select(Membership).where(Membership.id.in_({e.actor_membership_id for e in rows if e.actor_membership_id})))}
    return {"items": [{"id": e.id, "type": e.event_type, "old": e.old_value, "new": e.new_value, "meta": e.event_metadata,
                       "actor": who.get(e.actor_membership_id), "created_at": e.created_at} for e in rows]}


@router.post("/{id}/merge")
def merge(id: uuid.UUID, body: MergeIn, a: need("ticket.merge")):
    source, target = svc.get(a, id, lock=True), svc.get(a, body.into_ticket_id, lock=True)
    svc.merge(a, source, target)
    return shapes.ticket_full(a, svc.get(a, target.id))


@router.post("/{id}/links", status_code=201)
def link(id: uuid.UUID, body: LinkIn, a: need("ticket.update")):
    t = svc.get(a, id)
    svc.link(a, t, svc.get(a, body.ticket_id))
    return {"linked": svc.linked(a, t)}


@router.post("/{id}/resolve")
def resolve(id: uuid.UUID, body: ResolveIn, a: need("ticket.update")):
    svc.set_status(a, svc.get(a, id, lock=True), "resolved", body.note)
    return shapes.ticket_full(a, svc.get(a, id))


@router.post("/{id}/close")
def close(id: uuid.UUID, a: need("ticket.update")):
    svc.set_status(a, svc.get(a, id, lock=True), "closed")
    return shapes.ticket_full(a, svc.get(a, id))


@router.post("/{id}/reopen")
def reopen(id: uuid.UUID, a: Me):
    """For customers, limited by the organization's reopen policy."""
    t = svc.get(a, id, lock=True)
    days = a.db.get(Organization, a.org).settings.get("reopen_days", 7)
    if not a.is_requester:
        a.need("ticket.update")
    elif not svc.can_reopen(a.db, t, days):
        raise Invalid(f"Only tickets resolved in the last {days} days can be reopened. Please open a new one.")
    svc.change_status(a.db, t, "open", a.id)
    return shapes.ticket_full(a, svc.get(a, id))


@router.post("/{id}/csat")
def rate(id: uuid.UUID, body: CsatIn, a: Me):
    svc.get(a, id)
    if not a.is_requester:
        raise Invalid("Only the customer can rate a ticket.")
    s = a.db.scalar(select(CsatSurvey).where(CsatSurvey.ticket_id == id).with_for_update())
    if s is None:
        raise Invalid("There is no feedback request for this ticket.")
    if s.submitted_at:
        raise Invalid("You have already rated this ticket. Thank you.")
    s.rating, s.feedback, s.submitted_at = body.rating, body.feedback, now()
    return {"ok": True}
