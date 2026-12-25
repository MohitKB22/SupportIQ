"""Automation rules.

Rules are data checked against the fixed lists below. No expression or code from a user is ever run.

Safe by construction:
* An action never starts another rule, so rules cannot loop.
* Each rule runs once per event. The unique key in automation_runs also holds under concurrency.
* Each rule runs in its own savepoint. A failing rule is recorded and changes nothing.
"""
import logging
import uuid
from datetime import timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.security import now
from app.models import AutomationRule, AutomationRun, Organization, Team, Ticket, TicketCategory
from app.services.notifications import escalation_ids, notify, role_ids

log = logging.getLogger("supportiq")

TRIGGERS = {
    "ticket.created": "A ticket is created", "ticket.updated": "A ticket is updated",
    "ticket.priority_changed": "The priority changes", "ticket.status_changed": "The status changes",
    "ticket.customer_replied": "The customer replies", "ticket.resolved": "A ticket is resolved",
    "ticket.unassigned": "A ticket has no agent", "sla.at_risk": "An SLA deadline is close",
    "sla.breached": "An SLA deadline is missed",
}
FIELDS = {"priority": "Priority", "status": "Status", "ticket_type": "Type", "category": "Category", "team": "Team",
          "source": "Source", "subject": "Subject", "is_escalated": "Escalated", "has_agent": "Has an agent",
          "minutes_open": "Minutes since created"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(Strict):
    field: Literal["priority", "status", "ticket_type", "category", "team", "source", "subject", "is_escalated", "has_agent",
                   "minutes_open"]
    op: Literal["is", "is_not", "contains", "at_least"]
    value: str | bool | int = Field(union_mode="left_to_right")

    @model_validator(mode="after")
    def fits(self):
        if (self.field == "minutes_open") != (self.op == "at_least"):
            raise ValueError("Minutes since created uses 'at least', and only that field does")
        if self.op == "contains" and self.field != "subject":
            raise ValueError("Only the subject can use 'contains'")
        if self.field == "minutes_open":
            try:
                self.value = int(self.value)
            except ValueError:
                raise ValueError("Minutes must be a whole number") from None
        if self.field in ("is_escalated", "has_agent"):
            if str(self.value).lower() not in ("true", "false"):
                raise ValueError("Use true or false")
            self.value = str(self.value).lower() == "true"
        return self


class NotifyRole(Strict):
    type: Literal["notify_role"]
    role: Literal["owner", "admin", "manager", "agent"]


class NotifyLead(Strict):
    type: Literal["notify_team_lead"]


class AssignTeam(Strict):
    type: Literal["assign_team"]
    team_id: uuid.UUID


class SetPriority(Strict):
    type: Literal["set_priority"]
    priority: Literal["low", "medium", "high", "urgent"]


class AddTag(Strict):
    type: Literal["add_tag"]
    tag: Annotated[str, Field(min_length=1, max_length=80)]


class Escalate(Strict):
    type: Literal["escalate"]


class Reopen(Strict):
    type: Literal["reopen"]


class AskFeedback(Strict):
    type: Literal["send_csat"]


Action = Annotated[NotifyRole | NotifyLead | AssignTeam | SetPriority | AddTag | Escalate | Reopen | AskFeedback,
                   Field(discriminator="type")]
ACTIONS = {"notify_role": "Notify a role", "notify_team_lead": "Notify the team leader", "assign_team": "Assign to a team",
           "set_priority": "Set the priority", "add_tag": "Add a tag", "escalate": "Escalate to the team leader",
           "reopen": "Reopen, if the policy allows", "send_csat": "Ask the customer for feedback"}
conditions_adapter = TypeAdapter(list[Condition])
actions_adapter = TypeAdapter(list[Action])


def facts(db: Session, t: Ticket) -> dict:
    cat = db.get(TicketCategory, t.category_id) if t.category_id else None
    team = db.get(Team, t.assigned_team_id) if t.assigned_team_id else None
    return {"priority": t.priority, "status": t.status, "ticket_type": t.ticket_type, "category": cat.name if cat else "",
            "team": team.name if team else "", "source": t.source, "subject": t.subject, "is_escalated": t.is_escalated,
            "has_agent": t.assigned_agent_membership_id is not None,
            "minutes_open": int((now() - t.created_at).total_seconds() // 60)}


def check(c: Condition, f: dict) -> bool:
    actual = f[c.field]
    if c.op == "at_least":
        return actual >= c.value
    if isinstance(actual, bool):
        same = actual == c.value
    else:
        a, b = str(actual).lower(), str(c.value).lower()
        if c.op == "contains":
            return b in a
        same = a == b
    return same if c.op == "is" else not same


def evaluate(rule: AutomationRule, f: dict) -> tuple[bool, list[dict]]:
    steps = [{"condition": f"{FIELDS[c.field]} {c.op.replace('_', ' ')} {c.value}", "actual": f[c.field], "matched": check(c, f)}
             for c in conditions_adapter.validate_python(rule.conditions)]
    return all(s["matched"] for s in steps), steps


def perform(db: Session, t: Ticket, act, rule: AutomationRule) -> str:
    from app.services import tickets as svc
    title = f"{rule.name}: {svc.ref(t)}"
    where = ("ticket", t.id)
    match act:
        case NotifyRole():
            return f"Notified {notify(db, t.organization_id, role_ids(db, act.role), 'automation', title, t.subject, where)} people"
        case NotifyLead():
            ids = escalation_ids(db, t.assigned_team_id)
            return f"Notified {notify(db, t.organization_id, ids, 'automation', title, t.subject, where)} people"
        case AssignTeam():
            if db.get(Team, act.team_id) is None:
                raise ValueError("The team no longer exists")
            keep = t.assigned_agent_membership_id if t.assigned_team_id == act.team_id else None
            svc.do_assign(db, t, keep, act.team_id, None, automate=False)
            return "Assigned to the team"
        case SetPriority():
            if t.priority == act.priority:
                return "Priority was already set"
            old, t.priority = t.priority, act.priority
            db.flush()
            svc.sla.priority_changed(db, t)
            svc.record(db, t, None, "priority_changed", {"priority": old}, {"priority": act.priority}, rule=rule.name)
            return f"Priority set to {act.priority}"
        case AddTag():
            svc.set_tags(db, t, [act.tag], replace=False)
            return f"Tag {act.tag} added"
        case Escalate():
            return escalate(db, t, f"Rule: {rule.name}")
        case Reopen():
            days = db.get(Organization, t.organization_id).settings.get("reopen_days", 7)
            if not svc.can_reopen(db, t, days):
                return f"Not reopened: only tickets resolved in the last {days} days qualify"
            svc.change_status(db, t, "open", None, automate=False, rule=rule.name)
            return "Reopened"
        case AskFeedback():
            return "Feedback requested" if svc.ask_for_feedback(db, t) else "No feedback request was needed"
    raise ValueError("Unknown action")


def escalate(db: Session, t: Ticket, reason: str) -> str:
    from app.services import tickets as svc
    ids = escalation_ids(db, t.assigned_team_id)
    if not t.is_escalated:
        t.is_escalated = True
        svc.record(db, t, None, "escalated", {"is_escalated": False}, {"is_escalated": True}, reason=reason)
    n = notify(db, t.organization_id, ids, "sla_warning", f"{svc.ref(t)} was escalated to you", f"{t.subject}. {reason}",
               ("ticket", t.id))
    return f"Escalated, {n} people notified"


def run_trigger(db: Session, trigger: str, t: Ticket, event_key: str) -> list[AutomationRun]:
    rules = db.scalars(select(AutomationRule).where(AutomationRule.is_enabled, AutomationRule.trigger_type == trigger)
                       .order_by(AutomationRule.created_at)).all()
    runs = []
    for rule in rules:
        try:
            ok, steps = evaluate(rule, facts(db, t))
        except Exception as e:  # a rule saved by an older version may no longer validate
            ok, steps = True, [{"error": str(e)[:300]}]
        if not ok:
            continue
        run_id = uuid.uuid4()
        claimed = db.execute(insert(AutomationRun).values(
            id=run_id, organization_id=t.organization_id, automation_rule_id=rule.id, entity_type="ticket", entity_id=t.id,
            execution_status="running", execution_log=steps, idempotency_key=f"{rule.id}:{event_key}"
        ).on_conflict_do_nothing().returning(AutomationRun.id)).scalar()
        if not claimed:
            continue
        run = db.get(AutomationRun, run_id)
        entries, queued = list(steps), len(db.info.get("after_commit", []))
        try:
            with db.begin_nested():
                for act in actions_adapter.validate_python(rule.actions):
                    if rule.execution_mode == "log_only":
                        entries.append({"action": ACTIONS[act.type], "result": "Would run (log only)"})
                    else:
                        entries.append({"action": ACTIONS[act.type], "result": perform(db, t, act, rule)})
                db.flush()
            run.execution_status = "logged" if rule.execution_mode == "log_only" else "succeeded"
        except Exception as e:
            log.warning("automation rule failed", extra={"rule": str(rule.id), "error": str(e)})
            db.refresh(t)
            del db.info.get("after_commit", [])[queued:]  # its notifications were rolled back too
            entries.append({"error": str(e)[:300]})
            run.execution_status = "failed"
        run.execution_log, run.completed_at = entries, now()
        db.flush()
        runs.append(run)
    return runs


def run_unassigned(db: Session) -> int:
    """Visits tickets with no agent. The key per ticket means each rule alerts once, not every minute."""
    if not db.scalar(select(AutomationRule.id).where(AutomationRule.is_enabled,
                                                     AutomationRule.trigger_type == "ticket.unassigned").limit(1)):
        return 0
    rows = db.scalars(select(Ticket).where(Ticket.assigned_agent_membership_id.is_(None), Ticket.archived_at.is_(None),
                                           Ticket.status.in_(("new", "open")), Ticket.created_at > now() - timedelta(days=7)))
    return sum(len(run_trigger(db, "ticket.unassigned", t, f"unassigned:{t.id}")) for t in rows.all())


