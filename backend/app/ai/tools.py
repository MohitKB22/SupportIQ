"""Tools the assistant and MCP clients can use.

Every call: validates its input, runs as the signed-in person through the same services as the
website (so organization, role and workflow rules all apply), and is written to the audit log.
Tools that change data only create a proposal. A person approves it with a single-use token.
"""
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select

from app.ai import assistant, rag
from app.core.errors import AppError, Conflict, Forbidden
from app.core.redis import once
from app.core.security import sign, unsign
from app.models import Customer, Membership, Team, TeamMembership, Ticket, TicketComment
from app.permissions import STAFF
from app.services import sla
from app.services import tickets as svc
from app.services.common import Actor, audit, fetch


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketIn(In):
    ticket_id: uuid.UUID


class CustomerIn(In):
    customer_id: uuid.UUID


class TeamIn(In):
    team_id: uuid.UUID


class SearchTickets(In):
    query: str = Field(default="", max_length=200)
    status: Literal["new", "open", "in_progress", "pending_customer", "pending_third_party", "resolved", "closed"] | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    unassigned: bool = False


class SearchKb(In):
    query: str = Field(min_length=2, max_length=300)


class NoteIn(In):
    ticket_id: uuid.UUID
    content: str = Field(min_length=1, max_length=5000)


class StatusIn(In):
    ticket_id: uuid.UUID
    status: Literal["open", "in_progress", "pending_customer", "pending_third_party", "resolved", "closed"]


class NewTicketIn(In):
    subject: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3, max_length=10000)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    ticket_type: Literal["incident", "service_request"] = "incident"


def _brief(t: Ticket) -> dict:
    return {"id": t.id, "ref": svc.ref(t), "subject": t.subject, "status": t.status, "priority": t.priority, "created_at": t.created_at}


def get_ticket_details(a: Actor, i: TicketIn) -> dict:
    t = svc.get(a, i.ticket_id)
    comments = a.db.scalars(select(TicketComment).where(TicketComment.ticket_id == t.id).order_by(TicketComment.created_at.desc()).limit(10)).all()
    return _brief(t) | {
        "description": t.description, "type": t.ticket_type, "category": t.category and t.category.name, "team": t.team and t.team.name,
        "agent": t.agent and t.agent.user.full_name, "customer": t.customer and t.customer.company_name, "customer_id": t.customer_id,
        "comments": [{"by": c.author.user.full_name, "visibility": c.visibility, "text": c.content[:1000], "at": c.created_at} for c in reversed(comments)],
        "_sources": [{"kind": "ticket", "ticket_id": str(t.id), "title": f"{svc.ref(t)}: {t.subject}"}]}


def search_tickets(a: Actor, i: SearchTickets) -> dict:
    q = svc.visible(a)
    if i.query.strip():
        q = svc.search_filter(q, i.query)
    q = q.where(Ticket.status == i.status) if i.status else q
    q = q.where(Ticket.priority == i.priority) if i.priority else q
    if i.unassigned:
        q = q.where(Ticket.assigned_agent_membership_id.is_(None), Ticket.status.in_(svc.OPEN))
    total = a.db.scalar(select(func.count()).select_from(q.subquery()))
    return {"total": total, "tickets": [_brief(t) for t in a.db.scalars(q.order_by(Ticket.created_at.desc()).limit(10))]}


def get_customer_details(a: Actor, i: CustomerIn) -> dict:
    a.need("customer.view")
    c = fetch(a.db, Customer, i.customer_id, "customer")
    counts = dict(a.db.execute(select(Ticket.status, func.count()).where(Ticket.customer_id == c.id, Ticket.archived_at.is_(None)).group_by(Ticket.status)).all())
    return {"id": c.id, "company": c.company_name, "industry": c.industry, "account_status": c.account_status, "tickets_by_status": counts}


def _member_rows(a: Actor, team_id: uuid.UUID) -> list[dict]:
    n = select(func.count()).where(Ticket.assigned_agent_membership_id == Membership.id, Ticket.status.in_(svc.OPEN),
                                   Ticket.archived_at.is_(None)).correlate(Membership).scalar_subquery()
    rows = a.db.execute(select(Membership, n.label("n")).join(TeamMembership, TeamMembership.membership_id == Membership.id).where(
        TeamMembership.team_id == team_id, Membership.membership_status == "active", Membership.role.in_(STAFF)).order_by("n")).all()
    return [{"membership_id": m.id, "name": m.user.full_name, "open_tickets": k} for m, k in rows]


def get_agent_availability(a: Actor, i: TeamIn) -> dict:
    a.need("agent.view")
    team = fetch(a.db, Team, i.team_id, "team")
    return {"team": team.name, "agents": _member_rows(a, team.id), "note": "Availability is judged by open tickets. Presence is not tracked."}


def get_team_workload(a: Actor, i: TeamIn) -> dict:
    a.need("agent.view")
    team = fetch(a.db, Team, i.team_id, "team")
    base = select(func.count()).where(Ticket.assigned_team_id == team.id, Ticket.status.in_(svc.OPEN), Ticket.archived_at.is_(None))
    return {"team": team.name, "open_tickets": a.db.scalar(base), "unassigned": a.db.scalar(base.where(Ticket.assigned_agent_membership_id.is_(None))),
            "agents": _member_rows(a, team.id)}


def get_sla_status(a: Actor, i: TicketIn) -> dict:
    t = svc.get(a, i.ticket_id)
    return {"ref": svc.ref(t), "clocks": [sla.view(a.db, c) for c in t.clocks]}


def search_knowledge_base(a: Actor, i: SearchKb) -> dict:
    a.need("kb.view")
    hits = rag.retrieve(a.db, i.query, public_only=False)
    return {"articles": [{"title": h["title"], "visibility": h["visibility"], "passage": h["passage"]} for h in hits],
            "_sources": [{"kind": "article", "article_id": str(h["article_id"]), "title": h["title"]} for h in hits]}


def get_related_tickets(a: Actor, i: TicketIn) -> dict:
    t = svc.get(a, i.ticket_id)
    return {"linked": svc.linked(a, t), "tickets": [_brief(x) | {"resolution": assistant.resolution_of(a.db, x) if x.status in svc.DONE else None}
                                                    for x in assistant.similar(a, t)]}


def suggest_ticket_assignment(a: Actor, i: TicketIn) -> dict:
    a.need("agent.view")
    t = svc.get(a, i.ticket_id)
    team_id = t.assigned_team_id or (t.category.default_team_id if t.category else None)
    if team_id is None:
        return {"suggestions": [], "note": "Set a team or category first."}
    return {"team": a.db.get(Team, team_id).name, "suggestions": _member_rows(a, team_id)[:3], "reason": "Fewest open tickets on the team"}


def draft_ticket_reply(a: Actor, i: TicketIn) -> dict:
    t = svc.get(a, i.ticket_id)
    r = assistant.suggest(a, t)
    return {"draft": r.draft_response, "note": "This is a draft. Nothing was sent.", "_sources": r.source_references}


def add_internal_note(a: Actor, i: NoteIn) -> dict:
    svc.comment(a, svc.get(a, i.ticket_id, lock=True), i.content, "internal")
    return {"done": "Note added"}


def update_ticket_status(a: Actor, i: StatusIn) -> dict:
    t = svc.set_status(a, svc.get(a, i.ticket_id, lock=True), i.status)
    return {"done": f"{svc.ref(t)} is now {svc.LABEL[t.status]}"}


def create_ticket_from_conversation(a: Actor, i: NewTicketIn) -> dict:
    t = svc.create(a, i.model_dump() | {"source": "chat"})
    return {"done": f"{svc.ref(t)} was created", "ticket_id": t.id}


@dataclass(frozen=True)
class Tool:
    fn: Callable
    schema: type[In]
    description: str
    permission: str
    changes: bool = False
    mcp: bool = False


TOOLS: dict[str, Tool] = {f.__name__: Tool(f, s, d, p, **k) for f, s, d, p, k in [
    (get_ticket_details, TicketIn, "Get one ticket with its latest comments.", "ticket.view", {"mcp": True}),
    (search_tickets, SearchTickets, "Search tickets by words, SIQ number, status or priority.", "ticket.view", {"mcp": True}),
    (get_customer_details, CustomerIn, "Get a customer and their ticket counts.", "customer.view", {}),
    (get_agent_availability, TeamIn, "See how many open tickets each agent on a team has.", "agent.view", {}),
    (get_team_workload, TeamIn, "See a team's open and unassigned tickets.", "agent.view", {}),
    (get_sla_status, TicketIn, "Get a ticket's SLA deadlines and state.", "ticket.view", {"mcp": True}),
    (search_knowledge_base, SearchKb, "Search published knowledge articles.", "kb.view", {"mcp": True}),
    (get_related_tickets, TicketIn, "Find similar tickets and how they were solved.", "ticket.view", {"mcp": True}),
    (suggest_ticket_assignment, TicketIn, "Suggest who should take a ticket.", "agent.view", {}),
    (draft_ticket_reply, TicketIn, "Draft a reply to the customer. Does not send it.", "ticket.update", {"mcp": True}),
    (create_ticket_from_conversation, NewTicketIn, "Create a ticket. Needs approval.", "ticket.create", {"changes": True}),
    (add_internal_note, NoteIn, "Add an internal note. Needs approval.", "ticket.update", {"changes": True}),
    (update_ticket_status, StatusIn, "Change a ticket's status. Needs approval.", "ticket.update", {"changes": True}),
]}


def catalog(a: Actor, mcp_only: bool = False) -> list[dict]:
    return [{"name": n, "description": t.description, "schema": t.schema.model_json_schema()} for n, t in TOOLS.items()
            if a.can(t.permission) and (t.mcp or not mcp_only)]


def _summary(a: Actor, name: str, i: In) -> str:
    if isinstance(i, NewTicketIn):
        return f"Create a {i.priority} ticket: {i.subject}"
    t = svc.get(a, i.ticket_id)
    if isinstance(i, StatusIn):
        svc.check_transition(t.status, i.status)
        return f"Change {svc.ref(t)} from {svc.LABEL[t.status]} to {svc.LABEL[i.status]}"
    return f"Add an internal note to {svc.ref(t)}: {i.content[:200]}"


def run(a: Actor, name: str, args: dict, approved: bool = False) -> dict:
    """Never raises for a bad call. The model gets the reason and can correct itself."""
    tool = TOOLS.get(name)
    outcome = "ok"
    try:
        if tool is None:
            raise Forbidden("There is no such tool.")
        a.need("ai.use")
        a.need(tool.permission)
        i = tool.schema.model_validate(args)
        if tool.changes and not approved:
            outcome = "proposed"
            token = sign("ai_action", timedelta(minutes=10), tool=name, args=i.model_dump(mode="json"), member=a.id, org=a.org)
            return {"needs_approval": {"tool": name, "summary": _summary(a, name, i), "token": token}}
        with a.db.begin_nested():
            return tool.fn(a, i)
    except ValidationError as e:
        outcome = "invalid"
        return {"error": "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])}
    except AppError as e:
        outcome = "refused"
        return {"error": e.message}
    finally:
        audit(a, "ai.tool", "ai_tool", tool=name[:60], outcome=outcome, args={k: str(v)[:200] for k, v in list(args.items())[:8]})
        a.db.flush()


def approve(a: Actor, token: str) -> dict:
    c = unsign("ai_action", token)
    if c["member"] != str(a.id) or c["org"] != str(a.org):
        raise Forbidden("This action was proposed to someone else.")
    if not once(f"ai:{c['jti']}", 900):
        raise Conflict("This action was already used. Ask the assistant again.")
    r = run(a, c["tool"], c["args"], approved=True)
    if "error" in r:
        raise Conflict(r["error"])
    return r

