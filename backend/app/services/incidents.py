import uuid

from sqlalchemy import func, select, text

from app.core.errors import Conflict, Invalid
from app.core.security import now
from app.models import Incident, IncidentTicket, IncidentUpdate, Membership, Team, Ticket
from app.permissions import ADMIN, MANAGER, OWNER, STAFF
from app.services import tickets
from app.services.common import Actor, audit, fetch
from app.services.notifications import notify, role_ids

FLOW = ["detected", "investigating", "identified", "monitoring", "resolved", "closed"]
SEV = {"sev1": "SEV-1", "sev2": "SEV-2", "sev3": "SEV-3", "sev4": "SEV-4"}


def ref(i: Incident) -> str:
    return f"INC-{i.incident_number}"


def allowed(old: str) -> list[str]:
    """Forward to any later stage up to resolved, back to investigating if it returns, and closed only after resolved."""
    if old == "closed":
        return []
    if old == "resolved":
        return ["investigating", "closed"]
    ahead = FLOW[FLOW.index(old) + 1:5]
    return (["investigating"] if old in ("identified", "monitoring") else []) + ahead


def log(a: Actor, i: Incident, kind: str, message: str) -> None:
    a.db.add(IncidentUpdate(id=uuid.uuid4(), organization_id=a.org, incident_id=i.id, actor_membership_id=a.id, kind=kind, message=message, created_at=now()))
    a.db.flush()


def _owner(a: Actor, id_: uuid.UUID | None) -> None:
    if id_:
        m = a.db.get(Membership, id_)
        if m is None or m.role not in STAFF or m.membership_status != "active":
            raise Invalid("Choose an active member of the support team.")


def _alert(a: Actor, i: Incident, title: str) -> None:
    who = role_ids(a.db, OWNER, ADMIN, MANAGER) | ({i.owner_membership_id} if i.owner_membership_id else set())
    if i.team_id and (lead := a.db.scalar(select(Team.team_lead_membership_id).where(Team.id == i.team_id))):
        who.add(lead)
    notify(a.db, a.org, who, "critical_incident", title, i.title, ("incident", i.id), skip=a.id)


def create(a: Actor, data: dict) -> Incident:
    a.need("incident.manage")
    links = data.pop("ticket_ids", [])
    _owner(a, data.get("owner_membership_id"))
    if data.get("team_id"):
        fetch(a.db, Team, data["team_id"], "team")
    a.db.execute(text("SELECT id FROM organizations WHERE id = :o FOR NO KEY UPDATE"), {"o": a.org})
    number = (a.db.scalar(select(func.max(Incident.incident_number))) or 100) + 1
    i = Incident(id=uuid.uuid4(), organization_id=a.org, incident_number=number, status="detected", is_escalated=False,
                 detected_at=data.pop("detected_at", None) or now(), **data)
    a.db.add(i)
    a.db.flush()
    log(a, i, "created", f"Incident opened as {SEV[i.severity]}")
    for t in links:
        link(a, i, t)
    if i.severity in ("sev1", "sev2"):
        _alert(a, i, f"{SEV[i.severity]} incident {ref(i)}")
    audit(a, "incident.create", "incident", i.id, severity=i.severity)
    return i


def update(a: Actor, i: Incident, data: dict) -> Incident:
    a.need("incident.manage")
    if i.status == "closed":
        raise Conflict("A closed incident cannot be edited.")
    status = data.pop("status", None)
    if "owner_membership_id" in data and data["owner_membership_id"] != i.owner_membership_id:
        _owner(a, data["owner_membership_id"])
        i.owner_membership_id = data.pop("owner_membership_id")
        name = a.db.get(Membership, i.owner_membership_id).user.full_name if i.owner_membership_id else "nobody"
        log(a, i, "owner", f"Owner set to {name}")
        notify(a.db, a.org, [i.owner_membership_id], "critical_incident", f"You own {ref(i)}", i.title, ("incident", i.id), skip=a.id)
    if data.get("severity") and data["severity"] != i.severity:
        log(a, i, "severity", f"Severity changed from {SEV[i.severity]} to {SEV[data['severity']]}")
        worse = data["severity"] < i.severity
        i.severity = data["severity"]
        if worse and i.severity in ("sev1", "sev2"):
            _alert(a, i, f"{ref(i)} is now {SEV[i.severity]}")
    for k, label in (("root_cause", "Root cause recorded"), ("resolution_notes", "Resolution notes updated")):
        if k in data and data[k] != getattr(i, k):
            log(a, i, k, label)
    if data.get("team_id"):
        fetch(a.db, Team, data["team_id"], "team")
    for k, v in data.items():
        setattr(i, k, v)
    if status:
        move(a, i, status)
    a.db.flush()
    return i


def move(a: Actor, i: Incident, status: str) -> None:
    if status == i.status:
        return
    if status not in allowed(i.status):
        raise Conflict(f"An incident cannot go from {i.status} to {status}.", code="invalid_transition")
    if status == "resolved" and not (i.resolution_notes or "").strip():
        raise Invalid("Write resolution notes before resolving the incident.")
    if status == "closed" and i.severity in ("sev1", "sev2") and not (i.root_cause or "").strip():
        raise Invalid("Record the root cause before closing a SEV-1 or SEV-2 incident.")
    old, i.status = i.status, status
    if status == "resolved":
        i.resolved_at = now()
    elif status == "investigating":
        i.resolved_at = None
    log(a, i, "status", f"Status changed from {old} to {status}")


def escalate(a: Actor, i: Incident, reason: str) -> Incident:
    a.need("incident.view")  # anyone on the team may raise the alarm
    if i.status in ("resolved", "closed"):
        raise Conflict("This incident is already resolved.")
    i.is_escalated = True
    log(a, i, "escalated", f"Escalated: {reason}")
    _alert(a, i, f"{ref(i)} was escalated")
    audit(a, "incident.escalate", "incident", i.id)
    return i


def link(a: Actor, i: Incident, ticket_id: uuid.UUID) -> None:
    t = tickets.get(a, ticket_id)
    if a.db.get(IncidentTicket, (i.id, t.id)) is None:
        a.db.add(IncidentTicket(incident_id=i.id, ticket_id=t.id, organization_id=a.org))
        log(a, i, "ticket", f"Linked {tickets.ref(t)}: {t.subject}")


def linked(a: Actor, i: Incident) -> list[Ticket]:
    return list(a.db.scalars(tickets.visible(a).join(IncidentTicket, IncidentTicket.ticket_id == Ticket.id).where(IncidentTicket.incident_id == i.id)))


def updates(a: Actor, i: Incident) -> list[IncidentUpdate]:
    return list(a.db.scalars(select(IncidentUpdate).where(IncidentUpdate.incident_id == i.id).order_by(IncidentUpdate.created_at)))
