"""Roles and permissions. The backend is the only place these are decided."""
OWNER, ADMIN, MANAGER, AGENT, REQUESTER = "owner", "admin", "manager", "agent", "requester"
ROLES = (OWNER, ADMIN, MANAGER, AGENT, REQUESTER)
STAFF = (OWNER, ADMIN, MANAGER, AGENT)
RANK = {OWNER: 5, ADMIN: 4, MANAGER: 3, AGENT: 2, REQUESTER: 1}

PERMISSIONS: dict[str, str] = {
    "ticket.create": "Create tickets",
    "ticket.view": "See tickets in own teams",
    "ticket.view_all": "See every ticket",
    "ticket.update": "Update tickets and reply",
    "ticket.assign": "Assign to other people and teams",
    "ticket.merge": "Merge duplicate tickets",
    "ticket.delete": "Archive tickets",
    "ticket.export": "Export tickets",
    "incident.view": "See incidents",
    "incident.manage": "Run incidents",
    "customer.view": "See customers",
    "customer.manage": "Edit customers",
    "agent.view": "See agents and teams",
    "team.manage": "Manage teams",
    "user.manage": "Invite and manage people",
    "sla.view": "See SLA policies",
    "sla.manage": "Edit SLA policies",
    "kb.view": "Read internal articles",
    "kb.write": "Write articles",
    "kb.publish": "Publish and archive articles",
    "automation.view": "See automation rules",
    "automation.manage": "Edit automation rules",
    "ai.use": "Use AI suggestions",
    "analytics.view": "See reports",
    "org.manage": "Edit organization settings",
    "role.manage": "Change role permissions",
    "integration.manage": "Manage integrations",
    "audit.view": "See the audit log",
    "billing.manage": "Manage the subscription",
}
_agent = {"ticket.create", "ticket.view", "ticket.update", "incident.view", "customer.view", "agent.view", "sla.view",
          "kb.view", "kb.write", "ai.use"}
_manager = _agent | {"ticket.assign", "ticket.merge", "ticket.export", "incident.manage", "customer.manage",
                     "kb.publish", "automation.view", "analytics.view"}
_admin = set(PERMISSIONS) - {"billing.manage"}
DEFAULTS: dict[str, set[str]] = {OWNER: set(PERMISSIONS), ADMIN: _admin, MANAGER: _manager, AGENT: _agent,
                                 REQUESTER: {"ticket.create"}}
# Only these roles can be adjusted, and never with powers that would let them raise themselves.
EDITABLE_ROLES = (MANAGER, AGENT)
LOCKED = {"org.manage", "role.manage", "billing.manage", "user.manage", "integration.manage", "audit.view"}


def permissions_for(role: str, org_settings: dict | None = None) -> set[str]:
    if role in EDITABLE_ROLES:
        custom = (org_settings or {}).get("role_permissions", {}).get(role)
        if custom is not None:
            return (set(custom) & set(PERMISSIONS)) - LOCKED
    return set(DEFAULTS.get(role, ()))
