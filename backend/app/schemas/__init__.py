"""Request bodies. Unknown fields are refused so mistakes surface early."""
import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from app.models import INCIDENT_STATUSES, PRIORITIES, SEVERITIES, TICKET_STATUSES, TICKET_TYPES

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Email = Annotated[EmailStr, AfterValidator(lambda v: v.lower())]
Priority = Literal[PRIORITIES]
Status = Literal[TICKET_STATUSES]
Type = Literal[TICKET_TYPES]


def _tz(v: str) -> str:
    if v not in available_timezones():
        raise ValueError("Choose a valid time zone, such as Asia/Kolkata")
    return v


def _password(v: str) -> str:
    if len(v) < 10:
        raise ValueError("Use at least 10 characters")
    if v.isalpha() or v.isdigit():
        raise ValueError("Mix letters with numbers or symbols")
    return v


Tz = Annotated[str, AfterValidator(_tz)]
Password = Annotated[str, Field(max_length=200), AfterValidator(_password)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(In):
    full_name: Name
    email: Email
    password: Password
    organization_name: Name
    timezone: Tz = "UTC"


class DemoLogin(In):
    role: Literal["customer", "agent", "admin"]


class Login(In):
    email: Email
    password: str = Field(max_length=200)


class ForgotPassword(In):
    email: Email


class ResetPassword(In):
    token: str
    password: Password


class AcceptInvite(In):
    token: str
    full_name: Name
    password: str = Field(max_length=200)


class SwitchOrg(In):
    organization_id: uuid.UUID


class ProfileIn(In):
    full_name: Name


class ChangePassword(In):
    current_password: str
    new_password: Password


class OrgCreate(In):
    name: Name
    timezone: Tz = "UTC"
    industry: Short | None = None
    owner_email: Email | None = None


class AiAutoApply(In):
    enabled: bool = False
    min_confidence: float = Field(default=0.9, ge=0.5, le=1)


class OrgUpdate(In):
    name: Name | None = None
    industry: Short | None = None
    timezone: Tz | None = None
    logo_url: Annotated[str, StringConstraints(pattern=r"^https://\S+$", max_length=500)] | None = None
    reopen_days: int | None = Field(default=None, ge=0, le=365)
    cost_per_hour: float | None = Field(default=None, ge=0, le=100000)
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    ai_auto_apply: AiAutoApply | None = None


class OrgStatus(In):
    status: Literal["active", "suspended"]


class PlanIn(In):
    plan: Literal["starter", "growth", "enterprise"]


class CustomFields(In):
    handling_minutes: int | None = Field(default=None, ge=0, le=100000)
    asset_tag: Annotated[str, StringConstraints(max_length=100)] | None = None


class TicketCreate(In):
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    description: Text
    ticket_type: Type = "incident"
    priority: Priority = "medium"
    category_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    customer_contact_id: uuid.UUID | None = None
    assigned_team_id: uuid.UUID | None = None
    assigned_agent_membership_id: uuid.UUID | None = None
    sla_policy_id: uuid.UUID | None = None
    due_at: datetime | None = None
    source: Literal["manual", "email", "api", "chat", "portal"] = "manual"
    tags: list[Annotated[str, StringConstraints(max_length=80)]] = Field(default=[], max_length=20)


class TicketUpdate(In):
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)] | None = None
    description: Text | None = None
    ticket_type: Type | None = None
    priority: Priority | None = None
    status: Status | None = None
    category_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    customer_contact_id: uuid.UUID | None = None
    due_at: datetime | None = None
    tags: list[Annotated[str, StringConstraints(max_length=80)]] | None = Field(default=None, max_length=20)
    custom_fields: CustomFields | None = None


class Assign(In):
    agent_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None


class CommentIn(In):
    content: Text
    visibility: Literal["public", "internal"] = "public"


class MergeIn(In):
    into_ticket_id: uuid.UUID


class LinkIn(In):
    ticket_id: uuid.UUID


class ResolveIn(In):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None


class BulkIn(In):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    status: Status | None = None
    priority: Priority | None = None
    assign: Assign | None = None
    add_tag: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None


class CategoryIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    description: Short | None = None
    parent_category_id: uuid.UUID | None = None
    default_team_id: uuid.UUID | None = None
    is_active: bool = True


class IncidentCreate(In):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    description: Text
    severity: Literal[SEVERITIES]
    owner_membership_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    ticket_ids: list[uuid.UUID] = Field(default=[], max_length=50)


class IncidentPatch(In):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)] | None = None
    description: Text | None = None
    severity: Literal[SEVERITIES] | None = None
    status: Literal[INCIDENT_STATUSES] | None = None
    owner_membership_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    root_cause: str | None = Field(default=None, max_length=20000)
    resolution_notes: str | None = Field(default=None, max_length=20000)


class ReasonIn(In):
    reason: Text


class CustomerIn(In):
    company_name: Name
    industry: Annotated[str, StringConstraints(max_length=100)] | None = None
    account_status: Literal["active", "at_risk", "inactive"] = "active"
    account_manager_membership_id: uuid.UUID | None = None
    phone: Annotated[str, StringConstraints(max_length=30)] | None = None
    website: Annotated[str, StringConstraints(max_length=300, pattern=r"^(https?://\S+)?$")] | None = None
    notes: str | None = Field(default=None, max_length=5000)


class CustomerPatch(CustomerIn):
    company_name: Name | None = None
    account_status: Literal["active", "at_risk", "inactive"] | None = None


class ContactIn(In):
    name: Name
    email: Email
    phone: Annotated[str, StringConstraints(max_length=30)] | None = None
    designation: Annotated[str, StringConstraints(max_length=100)] | None = None
    is_primary: bool = False


class InviteIn(In):
    full_name: Name
    email: Email
    role: Literal["admin", "manager", "agent", "requester", "owner"]
    team_ids: list[uuid.UUID] = []
    contact_id: uuid.UUID | None = None


class MemberPatch(In):
    role: Literal["owner", "admin", "manager", "agent", "requester"] | None = None
    status: Literal["active", "inactive"] | None = None
    team_ids: list[uuid.UUID] | None = None


class TeamIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
    description: Short | None = None
    team_lead_membership_id: uuid.UUID | None = None
    is_active: bool = True


class TeamPatch(TeamIn):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)] | None = None


class MemberIds(In):
    membership_ids: list[uuid.UUID] = Field(max_length=200)


class Target(In):
    response: int = Field(ge=60, le=31536000)
    resolution: int = Field(ge=60, le=31536000)

    @model_validator(mode="after")
    def order(self):
        if self.resolution < self.response:
            raise ValueError("Resolution cannot be due before the first response")
        return self


class Targets(In):
    low: Target
    medium: Target
    high: Target
    urgent: Target


class EscalationRule(In):
    metric: Literal["response", "resolution"]
    at_percent: int = Field(ge=10, le=300)


class PolicyIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
    description: Short | None = None
    business_hours_id: uuid.UUID | None = None
    priority_targets: Targets
    pause_statuses: list[Literal["pending_customer", "pending_third_party"]] = ["pending_customer", "pending_third_party"]
    escalation_rules: list[EscalationRule] = Field(default=[], max_length=10)
    is_default: bool = False
    is_active: bool = True


class Interval(In):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def order(self):
        if self.end_time <= self.start_time:
            raise ValueError("Closing time must be after opening time")
        return self


class HoursIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    timezone: Tz
    intervals: list[Interval] = Field(min_length=1, max_length=42)

    @model_validator(mode="after")
    def no_overlap(self):
        s = sorted(self.intervals, key=lambda i: (i.weekday, i.start_time))
        for x, y in zip(s, s[1:], strict=False):
            if x.weekday == y.weekday and y.start_time < x.end_time:
                raise ValueError("Opening hours on the same day overlap")
        return self


class HolidayIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
    holiday_date: date


class ArticleIn(In):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    content: Text
    summary: str | None = Field(default=None, max_length=1000)
    category_id: uuid.UUID | None = None
    visibility: Literal["internal", "public"] = "internal"
    tags: list[Annotated[str, StringConstraints(max_length=80)]] = Field(default=[], max_length=20)


class ArticlePatch(In):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)] | None = None
    content: Text | None = None
    summary: str | None = Field(default=None, max_length=1000)
    category_id: uuid.UUID | None = None
    visibility: Literal["internal", "public"] | None = None
    tags: list[Annotated[str, StringConstraints(max_length=80)]] | None = Field(default=None, max_length=20)


class SearchIn(In):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]


class TicketRef(In):
    ticket_id: uuid.UUID


class SuggestIn(In):
    ticket_id: uuid.UUID
    question: str = Field(default="", max_length=1000)


class ChatMessage(In):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=8000)


class ChatIn(In):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
    ticket_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def ends_with_user(self):
        if self.messages[-1].role != "user":
            raise ValueError("The last message must be from you")
        return self


class ApproveIn(In):
    token: str = Field(max_length=20000)


class FeedbackIn(In):
    analysis_id: uuid.UUID
    decisions: dict[Literal["category", "priority", "ticket_type", "team", "tags"], Literal["accepted", "rejected"]] = {}
    feedback: Literal["helpful", "not_helpful"] | None = None


class RuleIn(In):
    name: Name
    description: Short | None = None
    trigger_type: str
    conditions: list[dict] = Field(default=[], max_length=10)
    actions: list[dict] = Field(min_length=1, max_length=10)
    execution_mode: Literal["live", "log_only"] = "live"
    is_enabled: bool = True


class RulePatch(In):
    name: Name | None = None
    description: Short | None = None
    trigger_type: str | None = None
    conditions: list[dict] | None = Field(default=None, max_length=10)
    actions: list[dict] | None = Field(default=None, min_length=1, max_length=10)
    execution_mode: Literal["live", "log_only"] | None = None
    is_enabled: bool | None = None


class Channel(In):
    app: bool = True
    email: bool = False


class RolePermissions(In):
    permissions: list[str]


class TokenIn(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class CsatIn(In):
    rating: int = Field(ge=1, le=5)
    feedback: str | None = Field(default=None, max_length=2000)
