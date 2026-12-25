"""What a new organization starts with."""
import uuid
from datetime import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessHourInterval, BusinessHours, Membership, Organization, SlaPolicy, Team, TicketCategory, User
from app.permissions import OWNER
from app.services.common import slugify
from app.services.sla import DEFAULT_PAUSE, DEFAULT_TARGETS

PLANS = {"starter": {"name": "Starter", "seats": 5}, "growth": {"name": "Growth", "seats": 25}, "enterprise": {"name": "Enterprise", "seats": None}}


def create_organization(db: Session, name: str, timezone: str, owner: User | None, industry: str | None = None, defaults: bool = True) -> Organization:
    base, n = slugify(name), 1
    slug = base
    while db.scalar(select(Organization.id).where(Organization.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    o = Organization(id=uuid.uuid4(), name=name, slug=slug, timezone=timezone, industry=industry, status="active",
                     settings={"plan": "starter", "reopen_days": 7, "currency": "USD"}, next_ticket_number=1001)
    db.add(o)
    db.flush()
    if owner:
        db.add(Membership(id=uuid.uuid4(), organization_id=o.id, user_id=owner.id, role=OWNER, membership_status="active", preferences={}))
    hours = BusinessHours(id=uuid.uuid4(), organization_id=o.id, name="Weekdays 9 to 6", timezone=timezone, is_default=True)
    db.add(hours)
    db.flush()
    for d in range(5):
        db.add(BusinessHourInterval(organization_id=o.id, business_hours_id=hours.id, weekday=d, start_time=time(9), end_time=time(18)))
    db.add(SlaPolicy(id=uuid.uuid4(), organization_id=o.id, name="Standard", description="Counts every hour, day and night", priority_targets=DEFAULT_TARGETS,
                     pause_statuses=DEFAULT_PAUSE, escalation_rules=[{"metric": "resolution", "at_percent": 90}], is_default=True, is_active=True))
    if defaults:
        team = Team(id=uuid.uuid4(), organization_id=o.id, name="Technical Support", description="First point of contact", is_active=True)
        db.add(team)
        db.flush()
        for c in ("Network", "Hardware", "Software", "Email", "Access", "Security", "Billing"):
            db.add(TicketCategory(organization_id=o.id, name=c, default_team_id=team.id, is_active=True))
    db.flush()
    return o
