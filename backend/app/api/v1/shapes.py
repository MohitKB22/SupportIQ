"""How rows look in responses. Customer-facing shapes are separate functions, so internal fields cannot slip in."""
from app.models import Article, Incident, Membership, Ticket, TicketComment
from app.services import incidents, sla, tickets
from app.services.common import Actor


def person(m: Membership | None) -> dict | None:
    return m and {"id": m.id, "name": m.user.full_name}


def named(x, attr: str = "name") -> dict | None:
    return x and {"id": x.id, "name": getattr(x, attr)}


def ticket_row(a: Actor, t: Ticket) -> dict:
    if a.is_requester:
        return {"id": t.id, "ref": tickets.ref(t), "subject": t.subject, "status": t.status, "priority": t.priority,
                "ticket_type": t.ticket_type, "created_at": t.created_at, "updated_at": t.updated_at, "resolved_at": t.resolved_at}
    return {"id": t.id, "ref": tickets.ref(t), "subject": t.subject, "status": t.status, "priority": t.priority, "ticket_type": t.ticket_type,
            "source": t.source, "is_escalated": t.is_escalated, "category": named(t.category), "team": named(t.team), "agent": person(t.agent),
            "customer": named(t.customer, "company_name"), "tags": [g.name for g in t.tags], "due_at": t.due_at,
            "requester": {"name": t.contact.name} if t.contact else person(t.requester), "sla": [sla.view(a.db, c) for c in t.clocks],
            "created_at": t.created_at, "updated_at": t.updated_at, "resolved_at": t.resolved_at}


def ticket_full(a: Actor, t: Ticket) -> dict:
    base = ticket_row(a, t) | {"description": t.description}
    if a.is_requester:
        return base | {"category": t.category and t.category.name, "can_reply": t.status != "closed"}
    return base | {"first_responded_at": t.first_responded_at, "closed_at": t.closed_at, "custom_fields": t.custom_fields,
                   "contact": t.contact and {"id": t.contact.id, "name": t.contact.name, "email": t.contact.email, "phone": t.contact.phone},
                   "allowed_statuses": sorted(tickets.TRANSITIONS[t.status], key=tickets.TICKET_ORDER.index), "linked": tickets.linked(a, t),
                   "can": {"update": a.can("ticket.update") and t.status != "closed", "assign": a.can("ticket.assign") and t.status != "closed",
                           "merge": a.can("ticket.merge"), "delete": a.can("ticket.delete"), "ai": a.can("ai.use")}}


def comment(a: Actor, c: TicketComment, files: list) -> dict:
    return {"id": c.id, "content": c.content, "visibility": c.visibility, "created_at": c.created_at, "author": c.author.user.full_name,
            "from_staff": c.author.role != "requester", "mine": c.author_membership_id == a.id, "attachments": files}


def incident(a: Actor, i: Incident) -> dict:
    return {"id": i.id, "ref": incidents.ref(i), "title": i.title, "severity": i.severity, "status": i.status, "owner": person(i.owner), "team": named(i.team),
            "is_escalated": i.is_escalated, "detected_at": i.detected_at, "resolved_at": i.resolved_at}


def article(x: Article, full: bool = False) -> dict:
    out = {"id": x.id, "title": x.title, "slug": x.slug, "summary": x.summary, "category_id": x.category_id, "visibility": x.visibility, "status": x.status,
           "tags": x.tags, "version": x.current_version, "views": x.view_count, "published_at": x.published_at, "updated_at": x.updated_at}
    return out | {"content": x.content} if full else out
