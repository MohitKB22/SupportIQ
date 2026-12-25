"""Members, agents, teams and roles."""
import uuid
from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import delete, func, select

from app.api.deps import Staff, need
from app.api.v1 import shapes
from app.api.v1.auth import issue_link
from app.core.errors import Conflict, Forbidden, Invalid
from app.core.redis import rate_limit
from app.core.security import now
from app.db.session import after_commit, system_session
from app.models import CustomerContact, Membership, OneTimeToken, Organization, RefreshToken, Team, TeamMembership, Ticket, User
from app.permissions import DEFAULTS, EDITABLE_ROLES, LOCKED, OWNER, PERMISSIONS, RANK, REQUESTER, ROLES, STAFF, permissions_for
from app.schemas import InviteIn, MemberIds, MemberPatch, RolePermissions, TeamIn, TeamPatch
from app.services import analytics
from app.services.common import Actor, audit, fetch
from app.services.notifications import notify, role_ids
from app.services.setup import PLANS
from app.workers.queue import enqueue

router = APIRouter(tags=["People"])


def last_30(a: Actor) -> analytics.Range:
    return analytics.Range(now() - timedelta(days=30), now(), tz=a.organization.timezone)


def _outranks(a: Actor, role: str) -> None:
    """Nobody can grant, edit or remove a role above their own. Only owners handle owners."""
    if RANK[role] > RANK[a.role] or (role == OWNER and a.role != OWNER):
        raise Forbidden("You cannot manage someone with a higher role than yours.")


def _seats(a: Actor) -> None:
    limit = PLANS[a.organization.settings.get("plan", "starter")]["seats"]
    # NO KEY lock: counts seats one at a time, but lets the new membership row reference the organization.
    a.db.execute(select(Organization.id).where(Organization.id == a.org).with_for_update(key_share=True))
    used = a.db.scalar(select(func.count()).where(Membership.role.in_(STAFF), Membership.membership_status != "inactive"))
    if limit is not None and used >= limit:
        raise Conflict(f"Your plan includes {limit} team seats and all are in use. Change the plan on the billing page.", code="seat_limit")


def _set_teams(a: Actor, m: Membership, team_ids: list[uuid.UUID]) -> None:
    for t in team_ids:
        fetch(a.db, Team, t, "team")
    a.db.execute(delete(TeamMembership).where(TeamMembership.membership_id == m.id, TeamMembership.team_id.not_in(team_ids)))
    have = set(a.db.scalars(select(TeamMembership.team_id).where(TeamMembership.membership_id == m.id)))
    for t in set(team_ids) - have:
        a.db.add(TeamMembership(organization_id=a.org, team_id=t, membership_id=m.id))
    a.db.flush()


def _teams_of(a: Actor) -> dict:
    out: dict = {}
    for tm, t in a.db.execute(select(TeamMembership, Team).join(Team, Team.id == TeamMembership.team_id).order_by(Team.name)):
        out.setdefault(tm.membership_id, []).append({"id": t.id, "name": t.name})
    return out


def member_row(m: Membership, teams: dict) -> dict:
    return {"id": m.id, "name": m.user.full_name, "email": m.user.email, "role": m.role, "status": m.membership_status, "last_login_at": m.user.last_login_at,
            "joined_at": m.joined_at, "teams": teams.get(m.id, [])}


@router.get("/organizations/{id}/members", tags=["Organizations"])
def members(id: uuid.UUID, a: need("user.manage")):
    if id != a.org:
        raise Forbidden("You are not signed in to this organization.")
    teams = _teams_of(a)
    rows = a.db.scalars(select(Membership).join(User).order_by(User.full_name))
    return {"items": [member_row(m, teams) for m in rows]}


def invite(a: Actor, body: InviteIn) -> dict:
    _outranks(a, body.role)
    if body.role in STAFF:
        _seats(a)
    # Accounts are shared between organizations, so finding or creating one needs the system session.
    with system_session() as sys:
        u = sys.scalar(select(User).where(User.email == body.email))
        new_user = u is None
        if new_user:
            u = User(id=uuid.uuid4(), full_name=body.full_name, email=body.email)
            sys.add(u)
            sys.flush()
        m = sys.scalar(select(Membership).where(Membership.user_id == u.id, Membership.organization_id == a.org))
        if m and m.membership_status == "active":
            raise Conflict("This person is already a member.")
        if m is None:
            m = Membership(id=uuid.uuid4(), organization_id=a.org, user_id=u.id, role=body.role, membership_status="invited", preferences={})
            sys.add(m)
        m.role, m.membership_status = body.role, "invited"
        sys.flush()
        link = issue_link(sys, u, "invite", 72, a.org)
        sys.commit()
        mid, email = m.id, u.email
    a.db.expire_all()
    m = a.db.get(Membership, mid)
    if body.role in STAFF:
        _set_teams(a, m, body.team_ids)
    if body.contact_id:
        c = fetch(a.db, CustomerContact, body.contact_id, "contact")
        if c.membership_id and c.membership_id != mid:
            raise Conflict("This contact already has a portal account.")
        if c.email != email:
            raise Invalid("Use the contact's own email address.")
        c.membership_id = mid
    org_name = a.organization.name
    after_commit(a.db, lambda: enqueue("send_email", email, f"You are invited to {org_name} on SupportIQ", f"Open this link within three days:\n{link}"))
    if body.role in STAFF:
        notify(a.db, a.org, role_ids(a.db, "owner", "admin"), "agent_invited", f"{body.full_name} was invited", f"Role: {body.role}", skip=a.id)
    audit(a, "member.invite", "membership", mid, role=body.role)
    # The inviter can pass the link on by hand, which is needed when email is not set up.
    return {"id": mid, "invite_link": link}


@router.post("/agents/invite", status_code=201)
def invite_member(body: InviteIn, a: need("user.manage")):
    rate_limit(f"invite:{a.org}", 60, 3600)
    return invite(a, body)


@router.get("/agents")
def agents(a: need("agent.view")):
    teams = _teams_of(a)
    return {"items": [x | {"teams": teams.get(x["id"], [])} for x in analytics.agents(a.db, last_30(a))]}


@router.get("/agents/{id}")
def agent(id: uuid.UUID, a: need("agent.view")):
    m = fetch(a.db, Membership, id, "agent")
    if m.role == REQUESTER:
        raise Invalid("This person is a customer, not an agent.")
    x = analytics.agents(a.db, last_30(a), only=id)[0]
    from app.services import tickets as svc
    q = svc.visible(a).where(Ticket.assigned_agent_membership_id == id).options(*svc.LOADS)
    return x | {"teams": _teams_of(a).get(id, []),
                "open_tickets": [shapes.ticket_row(a, t) for t in a.db.scalars(q.where(Ticket.status.in_(svc.OPEN)).order_by(Ticket.due_at).limit(20)).unique()],
                "resolved_tickets": [shapes.ticket_row(a, t) for t in a.db.scalars(q.where(Ticket.status.in_(svc.DONE)).order_by(Ticket.resolved_at.desc()).limit(20)).unique()]}


@router.patch("/agents/{id}")
def edit_member(id: uuid.UUID, body: MemberPatch, a: need("user.manage")):
    m = a.db.scalar(select(Membership).where(Membership.id == id).with_for_update(of=Membership))
    if m is None:
        raise Invalid("This person is not a member.")
    _outranks(a, m.role)
    if m.id == a.id and (body.role or body.status):
        raise Conflict("You cannot change your own role or access.")
    before = {"role": m.role, "status": m.membership_status}
    if body.role and body.role != m.role:
        _outranks(a, body.role)
        if m.role == OWNER:
            _keep_owner(a, m)
        if m.role == REQUESTER:
            _seats(a)
        m.role = body.role
    if body.status and body.status != m.membership_status:
        if m.role == OWNER:
            _keep_owner(a, m)
        if body.status == "active":
            if m.membership_status == "invited":
                raise Conflict("This person must accept the invitation first.")
            if m.role in STAFF:
                _seats(a)
        m.membership_status = body.status
        if body.status == "inactive":
            with system_session() as sys:  # end their sessions here and cancel any open invitation
                sys.execute(RefreshToken.__table__.update().where(RefreshToken.user_id == m.user_id, RefreshToken.organization_id == a.org).values(revoked_at=now()))
                sys.execute(OneTimeToken.__table__.update().where(OneTimeToken.user_id == m.user_id, OneTimeToken.organization_id == a.org).values(used_at=now()))
                sys.commit()
    a.db.flush()
    if body.team_ids is not None:
        _set_teams(a, m, body.team_ids)
    audit(a, "member.update", "membership", m.id, before=before, after={"role": m.role, "status": m.membership_status})
    return member_row(m, _teams_of(a))


def _keep_owner(a: Actor, m: Membership) -> None:
    others = a.db.scalar(select(func.count()).where(Membership.role == OWNER, Membership.membership_status == "active", Membership.id != m.id))
    if not others:
        raise Conflict("An organization needs at least one active owner.")


# Teams ------------------------------------------------------------------------------------------

@router.get("/teams")
def teams(a: need("agent.view")):
    stats = {x["id"]: x for x in analytics.teams(a.db, last_30(a))}
    count = dict(a.db.execute(select(TeamMembership.team_id, func.count()).group_by(TeamMembership.team_id)).all())
    lead = {m.id: m for m in a.db.scalars(select(Membership).join(Team, Team.team_lead_membership_id == Membership.id))}
    return {"items": [{"id": t.id, "name": t.name, "description": t.description, "is_active": t.is_active, "members": count.get(t.id, 0),
                       "lead": shapes.person(lead.get(t.team_lead_membership_id)), "open": stats.get(t.id, {}).get("open", 0),
                       "unassigned": stats.get(t.id, {}).get("unassigned", 0), "resolved": stats.get(t.id, {}).get("resolved", 0)}
                      for t in a.db.scalars(select(Team).order_by(Team.is_active.desc(), Team.name))]}


def _lead(a: Actor, id_: uuid.UUID | None) -> None:
    if id_ and fetch(a.db, Membership, id_, "person").role not in STAFF:
        raise Invalid("A team leader must be on the support team.")


@router.post("/teams", status_code=201)
def create_team(body: TeamIn, a: need("team.manage")):
    _lead(a, body.team_lead_membership_id)
    t = Team(id=uuid.uuid4(), organization_id=a.org, **body.model_dump())
    a.db.add(t)
    a.db.flush()
    if t.team_lead_membership_id:
        a.db.add(TeamMembership(organization_id=a.org, team_id=t.id, membership_id=t.team_lead_membership_id))
    audit(a, "team.create", "team", t.id, name=t.name)
    return {"id": t.id}


@router.get("/teams/{id}")
def team(id: uuid.UUID, a: need("agent.view")):
    t = fetch(a.db, Team, id, "team")
    r = last_30(a)
    r.team = id
    return {"id": t.id, "name": t.name, "description": t.description, "is_active": t.is_active, "team_lead_membership_id": t.team_lead_membership_id,
            "members": analytics.agents(a.db, r), "kpis": analytics.kpis(a.db, r), "sla": analytics.sla(a.db, r)["compliance"]}


@router.patch("/teams/{id}")
def edit_team(id: uuid.UUID, body: TeamPatch, a: need("team.manage")):
    t = fetch(a.db, Team, id, "team")
    data = body.model_dump(exclude_unset=True)
    _lead(a, data.get("team_lead_membership_id"))
    for k, v in data.items():
        setattr(t, k, v)
    a.db.flush()
    audit(a, "team.update", "team", t.id)
    return {"id": t.id}


@router.post("/teams/{id}/members")
def set_members(id: uuid.UUID, body: MemberIds, a: need("team.manage")):
    """Sets the full member list."""
    t = fetch(a.db, Team, id, "team")
    ids = set(body.membership_ids)
    found = set(a.db.scalars(select(Membership.id).where(Membership.id.in_(ids), Membership.role.in_(STAFF))))
    if found != ids:
        raise Invalid("Only people on the support team can join a team.")
    a.db.execute(delete(TeamMembership).where(TeamMembership.team_id == id, TeamMembership.membership_id.not_in(ids)))
    have = set(a.db.scalars(select(TeamMembership.membership_id).where(TeamMembership.team_id == id)))
    for m in ids - have:
        a.db.add(TeamMembership(organization_id=a.org, team_id=id, membership_id=m))
    if t.team_lead_membership_id and t.team_lead_membership_id not in ids:
        t.team_lead_membership_id = None
    audit(a, "team.members", "team", id, count=len(ids))
    return {"members": len(ids)}


# Roles --------------------------------------------------------------------------------------------

@router.get("/roles")
def roles(a: Staff):
    return {"permissions": [{"key": k, "label": v, "locked": k in LOCKED} for k, v in PERMISSIONS.items()],
            "roles": [{"role": r, "editable": r in EDITABLE_ROLES and a.can("role.manage"), "permissions": sorted(permissions_for(r, a.organization.settings)),
                       "defaults": sorted(DEFAULTS[r])} for r in ROLES]}


@router.put("/roles/{role}")
def set_role(role: str, body: RolePermissions, a: need("role.manage")):
    if role not in EDITABLE_ROLES:
        raise Invalid("Only the manager and agent roles can be changed.")
    bad = set(body.permissions) - set(PERMISSIONS) | set(body.permissions) & LOCKED
    if bad:
        raise Invalid(f"These permissions cannot be given to this role: {', '.join(sorted(bad))}.")
    custom = {**a.organization.settings.get("role_permissions", {}), role: sorted(set(body.permissions))}
    a.organization.settings = {**a.organization.settings, "role_permissions": custom}
    audit(a, "role.update", "role", None, role=role, permissions=custom[role])
    return {"ok": True}


