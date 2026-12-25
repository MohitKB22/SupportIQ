"""Service-level clocks. Deadlines are always computed here, never in the browser.

A clock's deadline is: started_at + target + time spent paused, in counted time.
"""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import now
from app.models import BusinessHoliday, BusinessHourInterval, BusinessHours, SlaClock, SlaPolicy, Ticket
from app.services.clock import Calendar, add_time, elapsed

AT_RISK_SHARE = 0.25  # at risk when a quarter of the target or less is left
DEFAULT_TARGETS = {"urgent": {"response": 900, "resolution": 14400}, "high": {"response": 3600, "resolution": 28800},
                   "medium": {"response": 14400, "resolution": 86400}, "low": {"response": 28800, "resolution": 259200}}
DEFAULT_PAUSE = ["pending_customer", "pending_third_party"]


def calendar_for(db: Session, policy: SlaPolicy) -> Calendar | None:
    cache = db.info.setdefault("calendars", {})
    key = policy.business_hours_id
    if key is None:
        return None
    if key not in cache:
        hours = db.get(BusinessHours, key)
        by_day: dict[int, list] = {}
        for i in db.scalars(select(BusinessHourInterval).where(BusinessHourInterval.business_hours_id == key)):
            by_day.setdefault(i.weekday, []).append((i.start_time, i.end_time))
        cache[key] = Calendar(hours.timezone, {d: tuple(v) for d, v in by_day.items()},
                              frozenset(db.scalars(select(BusinessHoliday.holiday_date))))
    return cache[key]


def default_policy(db: Session) -> SlaPolicy | None:
    return db.scalar(select(SlaPolicy).where(SlaPolicy.is_default, SlaPolicy.is_active))


def clocks(db: Session, ticket_id: uuid.UUID) -> list[SlaClock]:
    return list(db.scalars(select(SlaClock).where(SlaClock.ticket_id == ticket_id)))


def _due(db: Session, c: SlaClock) -> datetime:
    policy = db.get(SlaPolicy, c.sla_policy_id)
    return add_time(c.started_at, c.target_seconds + c.accumulated_paused_seconds, calendar_for(db, policy))


def start(db: Session, t: Ticket, at: datetime | None = None) -> None:
    policy = db.get(SlaPolicy, t.sla_policy_id) if t.sla_policy_id else default_policy(db)
    if policy is None:
        return
    t.sla_policy_id = policy.id
    for metric in ("response", "resolution"):
        c = SlaClock(organization_id=t.organization_id, ticket_id=t.id, sla_policy_id=policy.id, metric_type=metric,
                     target_seconds=policy.priority_targets[t.priority][metric], started_at=at or t.created_at or now(),
                     accumulated_paused_seconds=0)
        c.due_at = _due(db, c)
        db.add(c)
        if metric == "resolution":
            t.due_at = c.due_at
    db.flush()


def _pause(c: SlaClock, at: datetime) -> None:
    if c.paused_at is None and c.completed_at is None:
        c.paused_at = at


def _resume(db: Session, t: Ticket, c: SlaClock, since: datetime, at: datetime) -> None:
    policy = db.get(SlaPolicy, c.sla_policy_id)
    c.accumulated_paused_seconds += int(elapsed(since, at, calendar_for(db, policy)))
    c.paused_at = None
    c.due_at = _due(db, c)
    if c.metric_type == "resolution":
        t.due_at = c.due_at


def _complete(c: SlaClock, at: datetime) -> None:
    if c.completed_at is None:
        # Judge a paused clock by the moment it was paused.
        if c.breached_at is None and (c.paused_at or at) > c.due_at:
            c.breached_at = c.due_at
        c.completed_at, c.paused_at = at, None


def responded(db: Session, t: Ticket, at: datetime) -> None:
    for c in clocks(db, t.id):
        if c.metric_type == "response":
            _complete(c, at)


def status_changed(db: Session, t: Ticket, old: str, new: str, at: datetime) -> None:
    done = ("resolved", "closed")
    for c in clocks(db, t.id):
        pause_on = db.get(SlaPolicy, c.sla_policy_id).pause_statuses
        if new in done:
            _complete(c, at)
        elif old in done and c.metric_type == "resolution" and c.completed_at:
            finished, c.completed_at = c.completed_at, None  # reopened: time while resolved does not count
            _resume(db, t, c, finished, at)
        elif new in pause_on:
            _pause(c, at)
        elif c.paused_at:
            _resume(db, t, c, c.paused_at, at)


def priority_changed(db: Session, t: Ticket) -> None:
    """New targets count from when the ticket opened. A breach that already happened stays on record."""
    for c in clocks(db, t.id):
        if c.completed_at:
            continue
        policy = db.get(SlaPolicy, c.sla_policy_id)
        c.target_seconds = policy.priority_targets[t.priority][c.metric_type]
        c.due_at = _due(db, c)
        c.warned_at = None
        if c.metric_type == "resolution":
            t.due_at = c.due_at


def view(db: Session, c: SlaClock, at: datetime | None = None) -> dict:
    """What the interface shows. `remaining_seconds` is counted time, and stops while paused."""
    at = at or now()
    cal = calendar_for(db, db.get(SlaPolicy, c.sla_policy_id))
    until = c.completed_at or c.paused_at or at
    remaining = elapsed(until, c.due_at, cal) if until <= c.due_at else -elapsed(c.due_at, until, cal)
    if c.completed_at:
        state = "breached" if c.breached_at else "met"
    elif c.breached_at or remaining < 0 or until > c.due_at:
        state = "breached"
    elif c.paused_at:
        state = "paused"
    else:
        state = "at_risk" if remaining <= c.target_seconds * AT_RISK_SHARE else "on_track"
    return {"metric": c.metric_type, "state": state, "due_at": c.due_at, "started_at": c.started_at,
            "target_seconds": c.target_seconds, "remaining_seconds": int(remaining), "paused_at": c.paused_at,
            "paused_seconds": c.accumulated_paused_seconds, "completed_at": c.completed_at, "breached_at": c.breached_at,
            "business_hours": cal is not None, "server_time": at}
