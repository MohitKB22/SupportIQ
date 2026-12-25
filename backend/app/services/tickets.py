"""Ticket rules. Every way of changing a ticket (API, AI tools, MCP, automation) goes through here."""
import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy import Select, and_, delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.security import now
from app.db.session import after_commit
from app.models import (
    CsatSurvey, Customer, CustomerContact, Membership, Tag, Team, Ticket, TicketCategory, TicketComment, TicketEvent, TicketLink, TicketTag,
)
from app.permissions import STAFF
from app.services import sla
from app.services.common import Actor, audit, like
from app.services.notifications import notify, ticket_changed

DONE = ("resolved", "closed")
OPEN = ("new", "open", "in_progress", "pending_customer", "pending_third_party")
_working = {"open", "in_progress", "pending_customer", "pending_third_party", "resolved"}
TRANSITIONS: dict[str, set[str]] = {
    "new": _working, "open": _working - {"open"}, "in_progress": _working - {"in_progress"},
    "pending_customer": _working - {"pending_customer"}, "pending_third_party": _working - {"pending_third_party"},
    "resolved": {"open", "in_progress", "closed"}, "closed": set(),
}
TICKET_ORDER = ["new", "open", "in_progress", "pending_customer", "pending_third_party", "resolved", "closed"]
LABEL = {"new": "New", "open": "Open", "in_progress": "In progress", "pending_customer": "Pending customer",
         "pending_third_party": "Pending third party", "resolved": "Resolved", "closed": "Closed"}
LOADS = (joinedload(Ticket.category), joinedload(Ticket.team), joinedload(Ticket.customer), joinedload(Ticket.contact),
         joinedload(Ticket.agent), joinedload(Ticket.requester), selectinload(Ticket.clocks), selectinload(Ticket.tags))


def ref(t: Ticket) -> str:
    return f"SIQ-{t.ticket_number}"


# Reading ----------------------------------------------------------------------------------

def visible(a: Actor) -> Select:
    """The tickets this person may see. Used by every read, search, export and AI tool."""
    q = select(Ticket).where(Ticket.archived_at.is_(None))
    if a.is_requester:
        own = [Ticket.requester_membership_id == a.id]
        if a.contact:
            own.append(Ticket.customer_contact_id == a.contact.id)
        return q.where(or_(*own))
    a.need("ticket.view")
    if a.can("ticket.view_all"):
        return q
    return q.where(or_(Ticket.assigned_agent_membership_id == a.id, Ticket.assigned_team_id.in_(a.team_ids),
                       Ticket.created_by_membership_id == a.id,
                       and_(Ticket.assigned_team_id.is_(None), Ticket.assigned_agent_membership_id.is_(None))))


def get(a: Actor, ticket_id: uuid.UUID, lock: bool = False) -> Ticket:
    q = visible(a).where(Ticket.id == ticket_id)
    if lock:
        a.db.execute(select(Ticket.id).where(Ticket.id == ticket_id).with_for_update())
    t = a.db.scalar(q.options(*LOADS).execution_options(populate_existing=True))
    if t is None:
        raise NotFound("This ticket does not exist, or you cannot see it.")
    return t


def search_filter(q: Select, term: str) -> Select:
    term = term.strip()
    if m := re.fullmatch(r"(?:SIQ-)?#?(\d+)", term, re.I):
        return q.where(Ticket.ticket_number == int(m[1]))
    match = Ticket.search.op("@@")(text("websearch_to_tsquery('english', :term)").bindparams(term=term))
    return q.where(or_(match, Ticket.subject.ilike(like(term))))


# History -----------------------------------------------------------------------------------

def record(db: Session, t: Ticket, actor: uuid.UUID | None, kind: str, old: dict | None = None, new: dict | None = None,
           **meta) -> TicketEvent:
    e = TicketEvent(id=uuid.uuid4(), organization_id=t.organization_id, ticket_id=t.id, actor_membership_id=actor,
                    event_type=kind, old_value=old, new_value=new, event_metadata=meta, created_at=now())
    db.add(e)
    db.flush()
    return e


def _automate(db: Session, t: Ticket, trigger: str, event: TicketEvent) -> None:
    from app.automation.engine import run_trigger
    run_trigger(db, trigger, t, str(event.id))


# Checks ------------------------------------------------------------------------------------

def _check_agent(db: Session, membership_id: uuid.UUID | None) -> Membership | None:
    if membership_id is None:
        return None
    m = db.get(Membership, membership_id)
    if m is None or m.role not in STAFF or m.membership_status != "active":
        raise Invalid("Choose an active support agent.")
    return m


def _check(db: Session, model, id_: uuid.UUID | None, message: str):
    if id_ is None:
        return None
    row = db.get(model, id_)
    if row is None:
        raise Invalid(message)
    return row


def check_transition(old: str, new: str) -> None:
    if new != old and new not in TRANSITIONS[old]:
        raise Conflict(f"A ticket cannot go from {LABEL[old]} to {LABEL[new]}.", code="invalid_transition")


# Changing ------------------------------------------------------------------------------------

def next_number(db: Session, org: uuid.UUID) -> int:
    """One counter row per organization. The row lock makes numbers unique without gaps under load."""
    return db.execute(text("UPDATE organizations SET next_ticket_number = next_ticket_number + 1 "
                           "WHERE id = :o RETURNING next_ticket_number - 1"), {"o": org}).scalar_one()


def set_tags(db: Session, t: Ticket, names: list[str], replace: bool = True) -> None:
    clean = sorted({n.strip().lower()[:80] for n in names if n.strip()})
    if clean:
        db.execute(insert(Tag).values([{"organization_id": t.organization_id, "name": n} for n in clean])
                   .on_conflict_do_nothing())
    ids = list(db.scalars(select(Tag.id).where(Tag.name.in_(clean)))) if clean else []
    if replace:
        db.execute(delete(TicketTag).where(TicketTag.ticket_id == t.id, TicketTag.tag_id.not_in(ids)))
    if ids:
        db.execute(insert(TicketTag).values([{"organization_id": t.organization_id, "ticket_id": t.id, "tag_id": i}
                                             for i in ids]).on_conflict_do_nothing())


def create(a: Actor, data: dict) -> Ticket:
    a.need("ticket.create")
    db = a.db
    tags = data.pop("tags", None) or []
    if a.is_requester:
        # A customer describes the problem. Everything about handling it is decided by the support team.
        data = {k: v for k, v in data.items() if k in ("subject", "description", "ticket_type", "category_id", "priority")}
        if data.get("priority") == "urgent":
            data["priority"] = "high"
        if data.get("ticket_type") not in ("incident", "service_request"):
            data["ticket_type"] = "incident"
        tags = []
        data |= {"source": "portal", "requester_membership_id": a.id}
        if a.contact:
            data |= {"customer_id": a.contact.customer_id, "customer_contact_id": a.contact.id}
    contact = _check(db, CustomerContact, data.get("customer_contact_id"), "This contact does not exist.")
    if contact:
        if data.get("customer_id") and data["customer_id"] != contact.customer_id:
            raise Invalid("This contact belongs to another customer.")
        data["customer_id"] = contact.customer_id
        data["requester_membership_id"] = data.get("requester_membership_id") or contact.membership_id
    _check(db, Customer, data.get("customer_id"), "This customer does not exist.")
    category = _check(db, TicketCategory, data.get("category_id"), "This category does not exist.")
    _check(db, Team, data.get("assigned_team_id"), "This team does not exist.")
    _check_agent(db, data.get("assigned_agent_membership_id"))
    if category and not data.get("assigned_team_id"):
        data["assigned_team_id"] = category.default_team_id
    due = data.pop("due_at", None)
    t = Ticket(id=uuid.uuid4(), organization_id=a.org, ticket_number=next_number(db, a.org), created_by_membership_id=a.id,
               created_at=now(), **data)
    if t.assigned_agent_membership_id:
        t.status = "open"
    t.status = t.status or "new"
    t.priority = t.priority or "medium"
    db.add(t)
    db.flush()
    set_tags(db, t, tags)
    sla.start(db, t)
    if due:
        t.due_at = due
    e = record(db, t, a.id, "created", new={"status": t.status, "priority": t.priority})
    if t.assigned_agent_membership_id:
        notify(db, a.org, [t.assigned_agent_membership_id], "ticket_assigned", f"{ref(t)} is assigned to you", t.subject,
               ("ticket", t.id), skip=a.id)
    _automate(db, t, "ticket.created", e)
    from app.workers.queue import enqueue
    after_commit(db, lambda: enqueue("classify_ticket", str(a.org), str(t.id)))
    db.flush()
    return t


FIELDS = ("subject", "description", "ticket_type", "priority", "category_id", "customer_id", "customer_contact_id",
          "due_at", "custom_fields", "parent_ticket_id")
EVENT_FOR = {"priority": "priority_changed", "category_id": "category_changed"}


def _json(v):
    return str(v) if isinstance(v, uuid.UUID) else v.isoformat() if isinstance(v, datetime) else v


def update_fields(a: Actor, t: Ticket, changes: dict) -> Ticket:
    a.need("ticket.update")
    db = a.db
    if t.status == "closed":
        raise Conflict("A closed ticket cannot be edited.")
    if "tags" in changes:
        before = [g.name for g in t.tags]
        set_tags(db, t, changes.pop("tags") or [])
        db.expire(t, ["tags"])
        after = [g.name for g in t.tags]
        if before != after:
            record(db, t, a.id, "tags_changed", {"tags": before}, {"tags": after})
    if "customer_contact_id" in changes and changes["customer_contact_id"]:
        contact = _check(db, CustomerContact, changes["customer_contact_id"], "This contact does not exist.")
        changes["customer_id"] = contact.customer_id
    _check(db, TicketCategory, changes.get("category_id"), "This category does not exist.")
    _check(db, Customer, changes.get("customer_id"), "This customer does not exist.")
    triggers = []
    for f in FIELDS:
        if f not in changes or getattr(t, f) == changes[f]:
            continue
        old = getattr(t, f)
        setattr(t, f, changes[f])
        db.flush()
        e = record(db, t, a.id, EVENT_FOR.get(f, "updated"), {f: _json(old)}, {f: _json(changes[f])})
        if f == "priority":
            sla.priority_changed(db, t)
            triggers.append(("ticket.priority_changed", e))
        else:
            triggers.append(("ticket.updated", e))
    for trigger, e in triggers:
        _automate(db, t, trigger, e)
    ticket_changed(db, a.org, t.id)
    db.flush()
    return t


def change_status(db: Session, t: Ticket, new: str, actor: uuid.UUID | None, automate: bool = True, **meta) -> None:
    old = t.status
    if new == old:
        return
    check_transition(old, new)
    at = now()
    t.status = new
    if new in DONE:
        t.resolved_at = t.resolved_at or at
        t.closed_at = at if new == "closed" else None
    else:
        t.resolved_at = t.closed_at = None
    db.flush()
    sla.status_changed(db, t, old, new, at)
    kind = "resolved" if new == "resolved" else "closed" if new == "closed" else "reopened" if old in DONE else "status_changed"
    e = record(db, t, actor, kind, {"status": old}, {"status": new}, **meta)
    if new == "resolved" and t.requester_membership_id:
        notify(db, t.organization_id, [t.requester_membership_id], "ticket_resolved", f"{ref(t)} is resolved", t.subject,
               ("ticket", t.id), skip=actor)
    ticket_changed(db, t.organization_id, t.id)
    if automate:
        _automate(db, t, "ticket.resolved" if new == "resolved" else "ticket.status_changed", e)
    db.flush()


def set_status(a: Actor, t: Ticket, new: str, note: str | None = None) -> Ticket:
    a.need("ticket.update")
    change_status(a.db, t, new, a.id, **({"note": note} if note else {}))
    return t


def assign(a: Actor, t: Ticket, agent_id: uuid.UUID | None, team_id: uuid.UUID | None) -> Ticket:
    """Anyone who works tickets can take one. Giving work to someone else needs `ticket.assign`."""
    db = a.db
    a.need("ticket.update")
    if t.status == "closed":
        raise Conflict("A closed ticket cannot be assigned.")
    taking = agent_id == a.id and team_id == t.assigned_team_id
    if not taking and not a.can("ticket.assign"):
        raise Forbidden("Your role lets you take tickets, but not assign them to others.")
    agent = _check_agent(db, agent_id)
    _check(db, Team, team_id, "This team does not exist.")
    do_assign(db, t, agent.id if agent else None, team_id, a.id)
    return t


def do_assign(db: Session, t: Ticket, agent_id: uuid.UUID | None, team_id: uuid.UUID | None, actor: uuid.UUID | None,
              automate: bool = True) -> None:
    before = {"agent": _json(t.assigned_agent_membership_id), "team": _json(t.assigned_team_id)}
    old_agent = t.assigned_agent_membership_id
    t.assigned_agent_membership_id, t.assigned_team_id = agent_id, team_id
    after = {"agent": _json(agent_id), "team": _json(team_id)}
    if before == after:
        return
    db.flush()
    e = record(db, t, actor, "reassigned" if old_agent else "assigned", before, after)
    if t.status == "new" and agent_id:
        change_status(db, t, "open", actor, automate=False)
    if agent_id and agent_id != old_agent:
        notify(db, t.organization_id, [agent_id], "ticket_assigned", f"{ref(t)} is assigned to you", t.subject,
               ("ticket", t.id), skip=actor)
    if old_agent and old_agent != agent_id:
        notify(db, t.organization_id, [old_agent], "ticket_reassigned", f"{ref(t)} moved to someone else", t.subject,
               ("ticket", t.id), skip=actor)
    ticket_changed(db, t.organization_id, t.id)
    if automate:
        _automate(db, t, "ticket.updated", e)


def comment(a: Actor, t: Ticket, content: str, visibility: str = "public") -> TicketComment:
    db = a.db
    content = content.strip()
    if not content:
        raise Invalid("Write something first.")
    if a.is_requester:
        visibility = "public"
    else:
        a.need("ticket.update")
    if t.status == "closed":
        raise Conflict("This ticket is closed. Open a new one instead.")
    c = TicketComment(id=uuid.uuid4(), organization_id=a.org, ticket_id=t.id, author_membership_id=a.id, content=content,
                      visibility=visibility, created_at=now())
    db.add(c)
    db.flush()
    from_customer = a.is_requester
    e = record(db, t, a.id, "comment_added", new={"visibility": visibility, "comment_id": str(c.id)},
               from_customer=from_customer)
    ticket_changed(db, a.org, t.id, internal=visibility == "internal")
    if visibility == "internal":
        _mentions(db, a, t, content)
    elif from_customer:
        notify(db, a.org, [t.assigned_agent_membership_id], "customer_reply", f"New reply on {ref(t)}", content[:200],
               ("ticket", t.id))
        if t.status == "pending_customer":
            change_status(db, t, "open", a.id, reason="customer_replied")
        _automate(db, t, "ticket.customer_replied", e)
    else:
        if t.first_responded_at is None:
            t.first_responded_at = c.created_at
            sla.responded(db, t, c.created_at)
        if t.status == "new":
            change_status(db, t, "open", a.id)
        notify(db, a.org, [t.requester_membership_id], "ticket_reply", f"New reply on {ref(t)}", content[:200],
               ("ticket", t.id), skip=a.id)
    db.flush()
    return c


def _mentions(db: Session, a: Actor, t: Ticket, content: str) -> None:
    """@Full Name in an internal note."""
    if "@" not in content:
        return
    low = content.lower()
    people = db.scalars(select(Membership).where(Membership.role.in_(STAFF))).all()
    hit = [m.id for m in people if f"@{m.user.full_name.lower()}" in low]
    notify(db, a.org, hit, "mention", f"{a.membership.user.full_name} mentioned you on {ref(t)}", content[:200],
           ("ticket", t.id), skip=a.id)


def merge(a: Actor, source: Ticket, target: Ticket) -> Ticket:
    """Closes `source` as a duplicate of `target`. Replies are copied across, never moved,
    so both histories stay intact."""
    a.need("ticket.merge")
    db = a.db
    if source.id == target.id:
        raise Invalid("Choose a different ticket.")
    if source.status == "closed" or target.status == "closed":
        raise Conflict("Closed tickets cannot be merged.")
    if source.customer_id and target.customer_id and source.customer_id != target.customer_id:
        raise Conflict("These tickets belong to different customers.")
    db.add(TicketLink(organization_id=a.org, source_ticket_id=source.id, target_ticket_id=target.id, kind="duplicate_of"))
    count = 0
    for c in db.scalars(select(TicketComment).where(TicketComment.ticket_id == source.id).order_by(TicketComment.created_at)):
        db.add(TicketComment(organization_id=a.org, ticket_id=target.id, author_membership_id=c.author_membership_id,
                             content=f"[From {ref(source)}] {c.content}", visibility=c.visibility, created_at=c.created_at))
        count += 1
    db.flush()
    record(db, target, a.id, "merged_in", new={"ticket": ref(source), "comments": count})
    record(db, source, a.id, "merged_into", new={"ticket": ref(target)})
    change_status(db, source, "resolved", a.id, automate=False, reason="merged")
    change_status(db, source, "closed", a.id, automate=False, reason="merged")
    audit(a, "ticket.merge", "ticket", source.id, into=ref(target))
    return target


def archive(a: Actor, t: Ticket) -> None:
    a.need("ticket.delete")
    t.archived_at = now()
    for c in sla.clocks(a.db, t.id):
        sla._pause(c, t.archived_at)
    record(a.db, t, a.id, "archived")
    audit(a, "ticket.archive", "ticket", t.id, ticket=ref(t))


def link(a: Actor, t: Ticket, other: Ticket) -> None:
    a.need("ticket.update")
    if t.id == other.id:
        raise Invalid("Choose a different ticket.")
    a.db.execute(insert(TicketLink).values(organization_id=a.org, source_ticket_id=t.id, target_ticket_id=other.id,
                                           kind="related").on_conflict_do_nothing())
    record(a.db, t, a.id, "linked", new={"ticket": ref(other)})


def linked(a: Actor, t: Ticket) -> list[dict]:
    rows = a.db.scalars(select(TicketLink).where(or_(TicketLink.source_ticket_id == t.id, TicketLink.target_ticket_id == t.id)))
    out = []
    for k in rows:
        other_id = k.target_ticket_id if k.source_ticket_id == t.id else k.source_ticket_id
        other = a.db.scalar(visible(a).where(Ticket.id == other_id))
        if other:
            kind = k.kind if k.kind == "related" else "duplicate_of" if k.source_ticket_id == t.id else "has_duplicate"
            out.append({"id": other.id, "ref": ref(other), "subject": other.subject, "status": other.status, "kind": kind})
    return out


def can_reopen(db: Session, t: Ticket, days: int) -> bool:
    return t.status == "resolved" and t.resolved_at is not None and now() - t.resolved_at <= timedelta(days=days)


def ask_for_feedback(db: Session, t: Ticket) -> bool:
    if not t.requester_membership_id:
        return False
    done = db.execute(insert(CsatSurvey).values(organization_id=t.organization_id, ticket_id=t.id,
                                                customer_contact_id=t.customer_contact_id).on_conflict_do_nothing()
                      .returning(CsatSurvey.id)).scalar()
    if done:
        notify(db, t.organization_id, [t.requester_membership_id], "csat_request", f"How did we do on {ref(t)}?",
               "Rate our support in a few seconds.", ("ticket", t.id))
    return done is not None


