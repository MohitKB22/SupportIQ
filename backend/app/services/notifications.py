import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.redis import publish
from app.core.security import now
from app.db.session import after_commit
from app.models import Membership, Notification, Team
from app.permissions import MANAGER

log = logging.getLogger("supportiq")
TYPES = {
    "ticket_assigned": "Ticket assigned to me", "ticket_reassigned": "Ticket moved to someone else",
    "customer_reply": "Customer replies", "mention": "Someone mentions me", "sla_warning": "SLA deadline is close",
    "sla_breach": "SLA deadline missed", "critical_incident": "Critical incidents", "ticket_resolved": "Ticket resolved",
    "ticket_reply": "New reply on my request", "automation": "Automation alerts", "agent_invited": "New people invited",
    "csat_request": "Feedback requests",
}


def notify(db: Session, org: uuid.UUID, recipients: set[uuid.UUID] | list[uuid.UUID], kind: str, title: str, message: str,
           resource: tuple[str, uuid.UUID] | None = None, skip: uuid.UUID | None = None) -> int:
    ids = {r for r in recipients if r and r != skip}
    if not ids:
        return 0
    people = db.scalars(select(Membership).where(Membership.id.in_(ids), Membership.membership_status == "active")).all()
    sent = 0
    for m in people:
        choice = (m.preferences or {}).get(kind, {})
        if choice.get("app", True):
            n = Notification(id=uuid.uuid4(), organization_id=org, recipient_membership_id=m.id, notification_type=kind,
                             title=title[:200], message=message, resource_type=resource and resource[0],
                             resource_id=resource and resource[1], is_read=False, created_at=now())
            db.add(n)
            payload = {"type": "notification", "id": str(n.id), "kind": kind, "title": n.title, "message": message}
            after_commit(db, lambda mid=m.id, p=payload: publish(f"org:{org}:member:{mid}", p))
            sent += 1
        if choice.get("email", kind in ("sla_breach", "critical_incident", "ticket_reply", "csat_request")):
            from app.workers.queue import enqueue
            after_commit(db, lambda to=m.user.email: enqueue("send_email", to, title, message))
    return sent


def role_ids(db: Session, *roles: str) -> set[uuid.UUID]:
    return set(db.scalars(select(Membership.id).where(Membership.role.in_(roles), Membership.membership_status == "active")))


def escalation_ids(db: Session, team_id: uuid.UUID | None) -> set[uuid.UUID]:
    """The team's leader, or every support manager if the team has none."""
    lead = db.scalar(select(Team.team_lead_membership_id).where(Team.id == team_id)) if team_id else None
    return {lead} if lead else role_ids(db, MANAGER)


def ticket_changed(db: Session, org: uuid.UUID, ticket_id: uuid.UUID, internal: bool = False) -> None:
    """Tells open ticket pages to refresh. Carries no content, so nothing internal can leak."""
    after_commit(db, lambda: publish(f"org:{org}:ticket:{ticket_id}", {"type": "ticket_changed", "internal": internal}))
