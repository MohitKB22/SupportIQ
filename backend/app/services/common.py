"""The signed-in person, audit writing and small query helpers."""
import re
import uuid
from dataclasses import dataclass, field
from functools import cached_property

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound
from app.models import AuditLog, CustomerContact, Membership, Organization, TeamMembership
from app.permissions import REQUESTER, STAFF, permissions_for


@dataclass
class Actor:
    """Who is acting, in which organization, with which powers. Built fresh for every request."""
    db: Session
    membership: Membership
    organization: Organization
    ip: str | None = None
    agent: str | None = None
    via: str = "web"
    extra: dict = field(default_factory=dict)

    @property
    def id(self) -> uuid.UUID:
        return self.membership.id

    @property
    def org(self) -> uuid.UUID:
        return self.organization.id

    @property
    def role(self) -> str:
        return self.membership.role

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF

    @property
    def is_requester(self) -> bool:
        return self.role == REQUESTER

    @cached_property
    def permissions(self) -> set[str]:
        return permissions_for(self.role, self.organization.settings)

    @cached_property
    def team_ids(self) -> list[uuid.UUID]:
        return list(self.db.scalars(select(TeamMembership.team_id).where(TeamMembership.membership_id == self.id)))

    @cached_property
    def contact(self) -> CustomerContact | None:
        return self.db.scalar(select(CustomerContact).where(CustomerContact.membership_id == self.id))

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def need(self, permission: str) -> None:
        if not self.can(permission):
            raise Forbidden("Your role does not allow this.")


def audit(a: Actor, action: str, kind: str, resource_id: uuid.UUID | None = None, **meta) -> None:
    a.db.add(AuditLog(organization_id=a.org, actor_user_id=a.membership.user_id, action=action, resource_type=kind,
                      resource_id=resource_id, ip_address=a.ip, user_agent=(a.agent or "")[:400],
                      log_metadata={**meta, **({"via": a.via} if a.via != "web" else {})}))


def fetch(db: Session, model, id_: uuid.UUID, what: str):
    row = db.get(model, id_)
    if row is None:
        raise NotFound(f"This {what} does not exist.")
    return row


def page_of(db: Session, q: Select, page: int, size: int, unique: bool = False) -> dict:
    total = db.scalar(select(func.count()).select_from(q.order_by(None).options().subquery()))
    rows = db.scalars(q.limit(size).offset((page - 1) * size))
    return {"items": list(rows.unique() if unique else rows), "total": total, "page": page, "page_size": size}


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:140] or "item"


def like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
