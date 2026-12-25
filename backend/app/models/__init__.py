"""Database models. Column names follow the product specification.

Tables marked "added" are not in the specification's list of 27 but are needed by a
feature it asks for. docs/database-schema.md explains each one.
"""
import uuid
from datetime import date, datetime, time
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Computed, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    MetaData, SmallInteger, String, Text, Time, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

TICKET_TYPES = ("incident", "service_request", "problem", "change_request")
TICKET_STATUSES = ("new", "open", "in_progress", "pending_customer", "pending_third_party", "resolved", "closed")
PRIORITIES = ("low", "medium", "high", "urgent")
SOURCES = ("portal", "email", "api", "chat", "manual")
SEVERITIES = ("sev1", "sev2", "sev3", "sev4")
INCIDENT_STATUSES = ("detected", "investigating", "identified", "monitoring", "resolved", "closed")
ARTICLE_STATUSES = ("draft", "published", "archived")

TS = DateTime(timezone=True)
ID = UUID(as_uuid=True)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_N_name)s",
        "pk": "pk_%(table_name)s"})
    type_annotation_map = {uuid.UUID: ID, datetime: TS, dict: JSONB, list: JSONB, str: Text}


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(ID, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))


def created() -> Mapped[datetime]:
    return mapped_column(TS, server_default=func.now())


def updated() -> Mapped[datetime]:
    return mapped_column(TS, server_default=func.now(), onupdate=func.now())


def org() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))


def one_of(col: str, values: tuple[str, ...]) -> CheckConstraint:
    return CheckConstraint(f"{col} IN ({', '.join(repr(v) for v in values)})", name=col)


def same_org(col: str, table: str, ondelete: str | None = None) -> ForeignKeyConstraint:
    """A reference that cannot point at another organization's row."""
    if ondelete == "SET NULL":
        ondelete = f"SET NULL ({col})"
    return ForeignKeyConstraint(["organization_id", col], [f"{table}.organization_id", f"{table}.id"], ondelete=ondelete)


def org_key() -> UniqueConstraint:
    return UniqueConstraint("organization_id", "id")


# Identity -------------------------------------------------------------------------------

class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(150), unique=True)
    logo_url: Mapped[str | None]
    industry: Mapped[str | None] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(100), default="UTC")
    status: Mapped[str] = mapped_column(String(30), default="active", server_default="active")
    settings: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'"))
    next_ticket_number: Mapped[int] = mapped_column(BigInteger, default=1001, server_default="1001")  # added
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (one_of("status", ("active", "suspended")),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text, deferred=True)  # never loaded by tenant queries
    avatar_url: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    is_platform_admin: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # added: Super Admin
    email_verified_at: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lower"),)


class Membership(Base):
    __tablename__ = "organization_memberships"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(40))
    membership_status: Mapped[str] = mapped_column(String(30), default="active", server_default="active")
    preferences: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'"))  # added: notification choices
    joined_at: Mapped[datetime] = created()
    created_at: Mapped[datetime] = created()
    user: Mapped[User] = relationship(lazy="joined")
    __table_args__ = (UniqueConstraint("organization_id", "user_id"), org_key(),
                      one_of("role", ("owner", "admin", "manager", "agent", "requester")),
                      one_of("membership_status", ("active", "invited", "inactive")))


class RefreshToken(Base):  # added
    __tablename__ = "refresh_tokens"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()


class OneTimeToken(Base):  # added: password resets and invitations
    __tablename__ = "one_time_tokens"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()


class ApiToken(Base):  # added: MCP and API clients
    __tablename__ = "api_tokens"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    membership_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("membership_id", "organization_memberships", "CASCADE"),)


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None]
    team_lead_membership_id: Mapped[uuid.UUID | None]
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (UniqueConstraint("organization_id", "name"), org_key(),
                      same_org("team_lead_membership_id", "organization_memberships", "SET NULL"))


class TeamMembership(Base):
    __tablename__ = "team_memberships"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    team_id: Mapped[uuid.UUID]
    membership_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("team_id", "membership_id"), same_org("team_id", "teams", "CASCADE"),
                      same_org("membership_id", "organization_memberships", "CASCADE"),
                      Index(None, "organization_id", "membership_id"))


# Customers ------------------------------------------------------------------------------

class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    company_name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str | None] = mapped_column(String(100))
    account_status: Mapped[str] = mapped_column(String(30), default="active")
    account_manager_membership_id: Mapped[uuid.UUID | None]
    phone: Mapped[str | None] = mapped_column(String(30))
    website: Mapped[str | None]
    notes: Mapped[str | None]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (org_key(), one_of("account_status", ("active", "at_risk", "inactive")),
                      same_org("account_manager_membership_id", "organization_memberships", "SET NULL"),
                      Index(None, "organization_id", "company_name"))


class CustomerContact(Base):
    __tablename__ = "customer_contacts"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    customer_id: Mapped[uuid.UUID]
    membership_id: Mapped[uuid.UUID | None]  # added: the contact's portal account
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(30))
    designation: Mapped[str | None] = mapped_column(String(100))
    is_primary: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = created()
    __table_args__ = (org_key(), same_org("customer_id", "customers", "CASCADE"),
                      same_org("membership_id", "organization_memberships", "SET NULL"),
                      UniqueConstraint("organization_id", "email"), Index(None, "organization_id", "customer_id"))


# SLA ------------------------------------------------------------------------------------

class BusinessHours(Base):
    __tablename__ = "business_hours"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(100))
    is_default: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = created()
    intervals: Mapped[list["BusinessHourInterval"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    __table_args__ = (org_key(),)


class BusinessHourInterval(Base):
    __tablename__ = "business_hour_intervals"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    business_hours_id: Mapped[uuid.UUID]
    weekday: Mapped[int] = mapped_column(SmallInteger)  # 0 is Monday
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    __table_args__ = (same_org("business_hours_id", "business_hours", "CASCADE"),
                      CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
                      CheckConstraint("end_time > start_time", name="order"),
                      UniqueConstraint("business_hours_id", "weekday", "start_time"))


class BusinessHoliday(Base):
    __tablename__ = "business_holidays"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(150))
    holiday_date: Mapped[date] = mapped_column(Date)
    __table_args__ = (UniqueConstraint("organization_id", "holiday_date"),)


class SlaPolicy(Base):
    __tablename__ = "sla_policies"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None]
    business_hours_id: Mapped[uuid.UUID | None]  # empty means every hour counts
    priority_targets: Mapped[dict]
    pause_statuses: Mapped[list]
    escalation_rules: Mapped[list]
    is_default: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created()
    __table_args__ = (org_key(), same_org("business_hours_id", "business_hours", "SET NULL"),
                      Index("uq_sla_policies_one_default", "organization_id", unique=True,
                            postgresql_where=text("is_default")))


# Tickets --------------------------------------------------------------------------------

class TicketCategory(Base):
    __tablename__ = "ticket_categories"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None]
    parent_category_id: Mapped[uuid.UUID | None]
    default_team_id: Mapped[uuid.UUID | None]
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created()
    __table_args__ = (org_key(), UniqueConstraint("organization_id", "name"),
                      same_org("parent_category_id", "ticket_categories", "SET NULL"),
                      same_org("default_team_id", "teams", "SET NULL"),
                      CheckConstraint("parent_category_id <> id", name="not_own_parent"))


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_number: Mapped[int] = mapped_column(BigInteger)
    subject: Mapped[str] = mapped_column(String(300))
    description: Mapped[str]
    ticket_type: Mapped[str] = mapped_column(String(40), default="incident")
    status: Mapped[str] = mapped_column(String(40), default="new")
    priority: Mapped[str] = mapped_column(String(30), default="medium")
    source: Mapped[str] = mapped_column(String(30), default="manual")
    requester_membership_id: Mapped[uuid.UUID | None]
    customer_id: Mapped[uuid.UUID | None]
    customer_contact_id: Mapped[uuid.UUID | None]
    created_by_membership_id: Mapped[uuid.UUID]
    assigned_team_id: Mapped[uuid.UUID | None]
    assigned_agent_membership_id: Mapped[uuid.UUID | None]
    category_id: Mapped[uuid.UUID | None]
    parent_ticket_id: Mapped[uuid.UUID | None]
    sla_policy_id: Mapped[uuid.UUID | None]
    due_at: Mapped[datetime | None]
    first_responded_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]  # added: DELETE hides a ticket but keeps its history
    is_escalated: Mapped[bool] = mapped_column(default=False)
    custom_fields: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'"))
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(
        "to_tsvector('english', subject || ' ' || description)", persisted=True), deferred=True)
    category: Mapped[TicketCategory | None] = relationship(viewonly=True, foreign_keys="Ticket.category_id",
                                                           primaryjoin="Ticket.category_id == TicketCategory.id")
    team: Mapped[Team | None] = relationship(viewonly=True, foreign_keys="Ticket.assigned_team_id",
                                             primaryjoin="Ticket.assigned_team_id == Team.id")
    agent: Mapped[Membership | None] = relationship(viewonly=True, foreign_keys="Ticket.assigned_agent_membership_id",
                                                    primaryjoin="Ticket.assigned_agent_membership_id == Membership.id")
    requester: Mapped[Membership | None] = relationship(viewonly=True, foreign_keys="Ticket.requester_membership_id",
                                                        primaryjoin="Ticket.requester_membership_id == Membership.id")
    customer: Mapped[Customer | None] = relationship(viewonly=True, foreign_keys="Ticket.customer_id",
                                                     primaryjoin="Ticket.customer_id == Customer.id")
    contact: Mapped[CustomerContact | None] = relationship(viewonly=True, foreign_keys="Ticket.customer_contact_id",
                                                           primaryjoin="Ticket.customer_contact_id == CustomerContact.id")
    clocks: Mapped[list["SlaClock"]] = relationship(viewonly=True, order_by="SlaClock.metric_type")
    tags: Mapped[list["Tag"]] = relationship(viewonly=True, secondary="ticket_tags", order_by="Tag.name",
                                             primaryjoin="Ticket.id == TicketTag.ticket_id",
                                             secondaryjoin="TicketTag.tag_id == Tag.id")
    __table_args__ = (
        org_key(), UniqueConstraint("organization_id", "ticket_number"),
        one_of("ticket_type", TICKET_TYPES), one_of("status", TICKET_STATUSES), one_of("priority", PRIORITIES),
        one_of("source", SOURCES), CheckConstraint("parent_ticket_id <> id", name="not_own_parent"),
        CheckConstraint("(status IN ('resolved','closed')) = (resolved_at IS NOT NULL)", name="resolved_at"),
        same_org("requester_membership_id", "organization_memberships"), same_org("customer_id", "customers"),
        same_org("customer_contact_id", "customer_contacts", "SET NULL"),
        same_org("created_by_membership_id", "organization_memberships"),
        same_org("assigned_team_id", "teams", "SET NULL"),
        same_org("assigned_agent_membership_id", "organization_memberships", "SET NULL"),
        same_org("category_id", "ticket_categories", "SET NULL"), same_org("parent_ticket_id", "tickets", "SET NULL"),
        same_org("sla_policy_id", "sla_policies", "SET NULL"),
        Index(None, "organization_id", "status"), Index(None, "organization_id", "priority"),
        Index(None, "organization_id", "assigned_agent_membership_id"), Index(None, "organization_id", "created_at"),
        Index(None, "organization_id", "assigned_team_id"), Index(None, "organization_id", "customer_id"),
        Index(None, "organization_id", "requester_membership_id"), Index(None, "organization_id", "resolved_at"),
        Index("ix_tickets_search", "search", postgresql_using="gin"))


class TicketComment(Base):
    __tablename__ = "ticket_comments"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    author_membership_id: Mapped[uuid.UUID]
    content: Mapped[str]
    visibility: Mapped[str] = mapped_column(String(20))
    edited_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    author: Mapped[Membership] = relationship(viewonly=True, foreign_keys="TicketComment.author_membership_id",
                                              primaryjoin="TicketComment.author_membership_id == Membership.id")
    __table_args__ = (org_key(), same_org("ticket_id", "tickets", "CASCADE"),
                      same_org("author_membership_id", "organization_memberships"),
                      one_of("visibility", ("public", "internal")), Index(None, "organization_id", "ticket_id", "created_at"))


class TicketAttachment(Base):
    __tablename__ = "ticket_attachments"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    comment_id: Mapped[uuid.UUID | None]
    uploaded_by_membership_id: Mapped[uuid.UUID]
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str]
    content_type: Mapped[str] = mapped_column(String(150))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    visibility: Mapped[str] = mapped_column(String(20), default="public")  # added: files on internal notes stay internal
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("ticket_id", "tickets", "CASCADE"), same_org("comment_id", "ticket_comments", "CASCADE"),
                      same_org("uploaded_by_membership_id", "organization_memberships"),
                      one_of("visibility", ("public", "internal")), Index(None, "organization_id", "ticket_id"))


class TicketEvent(Base):
    __tablename__ = "ticket_events"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    actor_membership_id: Mapped[uuid.UUID | None]
    event_type: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[dict | None]
    new_value: Mapped[dict | None]
    event_metadata: Mapped[dict] = mapped_column("metadata", default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("ticket_id", "tickets", "CASCADE"),
                      same_org("actor_membership_id", "organization_memberships", "SET NULL"),
                      Index(None, "organization_id", "ticket_id", "created_at"),
                      Index(None, "organization_id", "event_type", "created_at"))


class Tag(Base):
    __tablename__ = "tags"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = created()
    __table_args__ = (org_key(), UniqueConstraint("organization_id", "name"))


class TicketTag(Base):
    __tablename__ = "ticket_tags"
    ticket_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tag_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = org()
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("ticket_id", "tickets", "CASCADE"), same_org("tag_id", "tags", "CASCADE"))


class TicketLink(Base):  # added: related tickets and merges
    __tablename__ = "ticket_links"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    source_ticket_id: Mapped[uuid.UUID]
    target_ticket_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("source_ticket_id", "tickets", "CASCADE"), same_org("target_ticket_id", "tickets", "CASCADE"),
                      one_of("kind", ("related", "duplicate_of")), UniqueConstraint("source_ticket_id", "target_ticket_id"),
                      CheckConstraint("source_ticket_id <> target_ticket_id", name="different"))


class SlaClock(Base):
    __tablename__ = "ticket_sla_clocks"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    sla_policy_id: Mapped[uuid.UUID]
    metric_type: Mapped[str] = mapped_column(String(30))
    target_seconds: Mapped[int] = mapped_column(BigInteger)  # added: keeps the promise made when the ticket opened
    started_at: Mapped[datetime]
    due_at: Mapped[datetime]
    paused_at: Mapped[datetime | None]
    accumulated_paused_seconds: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    warned_at: Mapped[datetime | None]  # added: one at-risk warning per clock
    escalated_at: Mapped[datetime | None]  # added
    breached_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("ticket_id", "metric_type"), same_org("ticket_id", "tickets", "CASCADE"),
                      same_org("sla_policy_id", "sla_policies"), one_of("metric_type", ("response", "resolution")),
                      Index("ix_ticket_sla_clocks_running", "organization_id", "due_at",
                            postgresql_where=text("completed_at IS NULL AND paused_at IS NULL")))


# Incidents (added: the specification describes the module but lists no table) --------------

class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    incident_number: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str]
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(30), default="detected")
    owner_membership_id: Mapped[uuid.UUID | None]
    team_id: Mapped[uuid.UUID | None]
    root_cause: Mapped[str | None]
    resolution_notes: Mapped[str | None]
    is_escalated: Mapped[bool] = mapped_column(default=False)
    detected_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    owner: Mapped[Membership | None] = relationship(viewonly=True, foreign_keys="Incident.owner_membership_id",
                                                    primaryjoin="Incident.owner_membership_id == Membership.id")
    team: Mapped[Team | None] = relationship(viewonly=True, foreign_keys="Incident.team_id", primaryjoin="Incident.team_id == Team.id")
    __table_args__ = (org_key(), UniqueConstraint("organization_id", "incident_number"), one_of("severity", SEVERITIES),
                      one_of("status", INCIDENT_STATUSES), same_org("team_id", "teams", "SET NULL"),
                      same_org("owner_membership_id", "organization_memberships", "SET NULL"),
                      Index(None, "organization_id", "status"))


class IncidentUpdate(Base):
    __tablename__ = "incident_updates"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    incident_id: Mapped[uuid.UUID]
    actor_membership_id: Mapped[uuid.UUID | None]
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str]
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("incident_id", "incidents", "CASCADE"),
                      same_org("actor_membership_id", "organization_memberships", "SET NULL"),
                      Index(None, "organization_id", "incident_id", "created_at"))


class IncidentTicket(Base):
    __tablename__ = "incident_tickets"
    incident_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    ticket_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = org()
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("incident_id", "incidents", "CASCADE"), same_org("ticket_id", "tickets", "CASCADE"))


# Knowledge and AI -------------------------------------------------------------------------

class Article(Base):
    __tablename__ = "knowledge_articles"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    title: Mapped[str] = mapped_column(String(300))
    slug: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None]
    content: Mapped[str]
    category_id: Mapped[uuid.UUID | None]
    tags: Mapped[list] = mapped_column(default=list, server_default=text("'[]'"))  # added
    author_membership_id: Mapped[uuid.UUID]
    visibility: Mapped[str] = mapped_column(String(20), default="internal")
    status: Mapped[str] = mapped_column(String(30), default="draft")
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    view_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # added
    published_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    search: Mapped[Any] = mapped_column(TSVECTOR, Computed(
        "setweight(to_tsvector('english', title), 'A') || to_tsvector('english', content)", persisted=True), deferred=True)
    __table_args__ = (org_key(), UniqueConstraint("organization_id", "slug"), one_of("visibility", ("internal", "public")),
                      one_of("status", ARTICLE_STATUSES), same_org("category_id", "ticket_categories", "SET NULL"),
                      same_org("author_membership_id", "organization_memberships"),
                      Index("ix_knowledge_articles_search", "search", postgresql_using="gin"))


class ArticleVersion(Base):  # added
    __tablename__ = "knowledge_article_versions"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    article_id: Mapped[uuid.UUID]
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str]
    editor_membership_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("article_id", "version"), same_org("article_id", "knowledge_articles", "CASCADE"),
                      same_org("editor_membership_id", "organization_memberships", "SET NULL"))


class Chunk(Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    article_id: Mapped[uuid.UUID]
    chunk_index: Mapped[int] = mapped_column(Integer)
    chunk_content: Mapped[str]
    embedding: Mapped[Any] = mapped_column(Vector())  # size depends on the model named in embedding_model
    embedding_model: Mapped[str] = mapped_column(String(120))  # added: vectors are only compared within one model
    chunk_metadata: Mapped[dict] = mapped_column("metadata", default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (UniqueConstraint("article_id", "chunk_index"), same_org("article_id", "knowledge_articles", "CASCADE"),
                      Index(None, "organization_id", "embedding_model"))


class AiAnalysis(Base):
    __tablename__ = "ai_ticket_analyses"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20), default="classification")  # added
    model_provider: Mapped[str] = mapped_column(String(50))
    model_name: Mapped[str] = mapped_column(String(120))
    predicted_category_id: Mapped[uuid.UUID | None]
    predicted_priority: Mapped[str | None] = mapped_column(String(30))
    predicted_type: Mapped[str | None] = mapped_column(String(40))
    sentiment: Mapped[str | None] = mapped_column(String(30))
    suggested_team_id: Mapped[uuid.UUID | None]
    suggested_tags: Mapped[list] = mapped_column(default=list)  # added
    confidence: Mapped[dict] = mapped_column(default=dict)
    explanations: Mapped[dict] = mapped_column(default=dict)  # added: one short reason per prediction
    summary: Mapped[str | None]
    recommended_actions: Mapped[list] = mapped_column(default=list)
    draft_response: Mapped[str | None]
    source_references: Mapped[list] = mapped_column(default=list)
    decisions: Mapped[dict] = mapped_column(default=dict)  # added: accepted or rejected, per field
    accepted_by_membership_id: Mapped[uuid.UUID | None]
    feedback: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = created()
    __table_args__ = (org_key(), same_org("ticket_id", "tickets", "CASCADE"),
                      same_org("predicted_category_id", "ticket_categories", "SET NULL"),
                      same_org("suggested_team_id", "teams", "SET NULL"),
                      same_org("accepted_by_membership_id", "organization_memberships", "SET NULL"),
                      CheckConstraint("feedback IN ('helpful','not_helpful')", name="feedback"),
                      Index(None, "organization_id", "ticket_id", "created_at"))


# Automation, notifications, feedback, audit --------------------------------------------------

class AutomationRule(Base):
    __tablename__ = "automation_rules"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None]
    trigger_type: Mapped[str] = mapped_column(String(60))
    conditions: Mapped[list]
    actions: Mapped[list]
    execution_mode: Mapped[str] = mapped_column(String(30), default="live")
    is_enabled: Mapped[bool] = mapped_column(default=True)
    created_by_membership_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = created()
    updated_at: Mapped[datetime] = updated()
    __table_args__ = (org_key(), one_of("execution_mode", ("live", "log_only")),
                      same_org("created_by_membership_id", "organization_memberships"),
                      Index(None, "organization_id", "trigger_type"))


class AutomationRun(Base):
    __tablename__ = "automation_runs"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    automation_rule_id: Mapped[uuid.UUID]
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID]
    execution_status: Mapped[str] = mapped_column(String(30))
    execution_log: Mapped[list]
    idempotency_key: Mapped[str] = mapped_column(String(255))
    started_at: Mapped[datetime] = created()
    completed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key"),
                      same_org("automation_rule_id", "automation_rules", "CASCADE"),
                      Index(None, "organization_id", "started_at"))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    recipient_membership_id: Mapped[uuid.UUID]
    notification_type: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str]
    resource_type: Mapped[str | None] = mapped_column(String(50))
    resource_id: Mapped[uuid.UUID | None]
    is_read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = created()
    __table_args__ = (same_org("recipient_membership_id", "organization_memberships", "CASCADE"),
                      Index(None, "organization_id", "recipient_membership_id", "created_at"))


class CsatSurvey(Base):
    __tablename__ = "csat_surveys"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = org()
    ticket_id: Mapped[uuid.UUID]
    customer_contact_id: Mapped[uuid.UUID | None]
    rating: Mapped[int | None] = mapped_column(SmallInteger)  # empty until the customer answers
    feedback: Mapped[str | None]
    submitted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created()  # added
    __table_args__ = (UniqueConstraint("ticket_id"), same_org("ticket_id", "tickets", "CASCADE"),
                      same_org("customer_contact_id", "customer_contacts", "SET NULL"),
                      CheckConstraint("rating BETWEEN 1 AND 5", name="rating"),
                      CheckConstraint("(rating IS NULL) = (submitted_at IS NULL)", name="submitted"))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(120))
    resource_type: Mapped[str] = mapped_column(String(80))
    resource_id: Mapped[uuid.UUID | None]
    ip_address: Mapped[Any] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None]
    log_metadata: Mapped[dict] = mapped_column("metadata", default=dict)
    created_at: Mapped[datetime] = created()
    __table_args__ = (Index(None, "organization_id", "created_at"),)


TENANT_TABLES = [t.name for t in Base.metadata.sorted_tables
                 if "organization_id" in t.c and t.name not in ("refresh_tokens", "one_time_tokens")]
APPEND_ONLY = ["ticket_events", "audit_logs", "incident_updates"]
_ = Boolean
