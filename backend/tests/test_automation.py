import uuid

import pytest

from app.automation.engine import run_trigger, run_unassigned
from app.models import AutomationRun, Ticket


def rule(org, name, trigger, conditions, actions, **kw):
    return org.owner.ok("POST", "/automation/rules", {"name": name, "trigger_type": trigger, "conditions": conditions, "actions": actions, **kw})


@pytest.fixture(autouse=True)
def only_my_rules(org):
    yield
    for r in org.owner.ok("GET", "/automation/rules")["items"]:
        org.owner.ok("DELETE", f"/automation/rules/{r['id']}")


def is_(field, value):
    return {"field": field, "op": "is", "value": value}


def test_category_rule_assigns_team_and_logs_the_run(org):
    r = rule(org, "Network to second team", "ticket.created", [is_("category", "network")], [{"type": "assign_team", "team_id": org.other_team}, {"type": "add_tag", "tag": "routed"}])
    t = org.ticket(category_id=org.categories["Network"])
    assert t["team"]["id"] == org.other_team and "routed" in t["tags"]
    assert org.ticket(category_id=org.categories["Email"])["team"]["id"] == org.team
    runs = org.owner.ok("GET", f"/automation/runs?rule_id={r['id']}")
    assert runs["total"] == 1 and runs["items"][0]["status"] == "succeeded" and runs["items"][0]["ticket"] == t["ref"]


def test_urgent_rule_notifies_managers(org):
    rule(org, "Urgent", "ticket.created", [is_("priority", "urgent")], [{"type": "notify_role", "role": "manager"}])
    t = org.ticket(priority="urgent")
    assert t["id"] in [n["resource_id"] for n in org.manager.ok("GET", "/notifications?type=automation")["items"]]


def test_actions_do_not_start_other_rules(org):
    """Two rules that would undo each other forever if actions could trigger rules."""
    rule(org, "Up", "ticket.priority_changed", [is_("priority", "low")], [{"type": "set_priority", "priority": "high"}])
    down = rule(org, "Down", "ticket.priority_changed", [is_("priority", "high")], [{"type": "set_priority", "priority": "low"}])
    t = org.ticket(priority="medium")
    assert org.owner.ok("PATCH", f"/tickets/{t['id']}", {"priority": "low"})["priority"] == "low"
    # Both rules see the one human change in turn: Up sets high, then Down sets low. Then it stops.
    assert org.owner.ok("GET", f"/automation/runs?rule_id={down['id']}")["total"] == 1


def test_same_event_runs_once(org):
    r = rule(org, "Once", "ticket.updated", [], [{"type": "add_tag", "tag": "once"}])
    t = org.ticket()
    with org.db() as db:
        row = db.get(Ticket, uuid.UUID(t["id"]))
        run_trigger(db, "ticket.updated", row, "event-1")
        run_trigger(db, "ticket.updated", row, "event-1")
        db.commit()
        assert db.query(AutomationRun).filter(AutomationRun.automation_rule_id == uuid.UUID(r["id"])).count() == 1


def test_failed_rule_changes_nothing(org):
    team = org.owner.ok("POST", "/teams", {"name": f"Temp {uuid.uuid4().hex[:6]}"})["id"]
    r = rule(org, "Breaks halfway", "ticket.created", [], [{"type": "add_tag", "tag": "half-done"}, {"type": "assign_team", "team_id": team}])
    with org.db() as db:
        from app.models import Team
        db.delete(db.get(Team, uuid.UUID(team)))
        db.commit()
    t = org.ticket()
    assert "half-done" not in t["tags"]
    run = org.owner.ok("GET", f"/automation/runs?rule_id={r['id']}")["items"][0]
    assert run["status"] == "failed" and "no longer exists" in run["log"][-1]["error"]


def test_log_only_and_disabled_rules_change_nothing(org):
    a = rule(org, "Dry", "ticket.created", [], [{"type": "add_tag", "tag": "dry"}], execution_mode="log_only")
    b = rule(org, "Off", "ticket.created", [], [{"type": "add_tag", "tag": "off"}], is_enabled=False)
    assert org.ticket()["tags"] == []
    assert org.owner.ok("GET", f"/automation/runs?rule_id={a['id']}")["items"][0]["status"] == "logged"
    assert org.owner.ok("GET", f"/automation/runs?rule_id={b['id']}")["total"] == 0


def test_resolved_rule_asks_for_feedback_and_customer_rates_once(org):
    rule(org, "Ask", "ticket.resolved", [], [{"type": "send_csat"}])
    t = org.ticket(by=org.requester)
    org.requester.fails("POST", f"/tickets/{t['id']}/csat", 422, {"rating": 5})
    org.owner.ok("POST", f"/tickets/{t['id']}/resolve", {})
    assert org.requester.ok("GET", f"/tickets/{t['id']}")["csat"]["rating"] is None
    org.requester.fails("POST", f"/tickets/{t['id']}/csat", 422, {"rating": 6})
    org.requester.ok("POST", f"/tickets/{t['id']}/csat", {"rating": 4, "feedback": "Good"})
    org.requester.fails("POST", f"/tickets/{t['id']}/csat", 422, {"rating": 1})


def test_customer_reply_reopens_within_policy(org):
    rule(org, "Reopen", "ticket.customer_replied", [is_("status", "resolved")], [{"type": "reopen"}])
    t = org.ticket(by=org.requester)
    org.owner.ok("POST", f"/tickets/{t['id']}/resolve", {})
    org.requester.ok("POST", f"/tickets/{t['id']}/comments", {"content": "Still broken"})
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["status"] == "open"
    org.owner.ok("PUT", f"/organizations/{org.id}", {"reopen_days": 0})
    org.owner.ok("POST", f"/tickets/{t['id']}/resolve", {})
    org.requester.ok("POST", f"/tickets/{t['id']}/comments", {"content": "Again"})
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["status"] == "resolved"
    org.owner.ok("PUT", f"/organizations/{org.id}", {"reopen_days": 7})


def test_unassigned_alert_fires_once_after_the_wait(org):
    r = rule(org, "Nobody", "ticket.unassigned", [{"field": "minutes_open", "op": "at_least", "value": 15}], [{"type": "notify_role", "role": "manager"}])
    t = org.ticket()
    runs = lambda: [x for x in org.owner.ok("GET", f"/automation/runs?rule_id={r['id']}&page_size=100")["items"] if x["ticket_id"] == t["id"]]  # noqa: E731
    with org.db() as db:
        run_unassigned(db)
        db.commit()
    assert not runs()
    with org.db() as db:
        from datetime import timedelta
        db.get(Ticket, uuid.UUID(t["id"])).created_at -= timedelta(minutes=20)
        db.flush()
        run_unassigned(db)
        run_unassigned(db)
        db.commit()
    assert len(runs()) == 1


@pytest.mark.parametrize("body", [
    {"trigger_type": "os.system"},
    {"actions": [{"type": "run_code", "code": "import os"}]},
    {"actions": [{"type": "set_priority", "priority": "extreme"}]},
    {"actions": [{"type": "add_tag", "tag": "x", "extra": 1}]},
    {"conditions": [{"field": "__class__", "op": "is", "value": "x"}]},
    {"conditions": [{"field": "priority", "op": "eval", "value": "x"}]},
    {"conditions": [{"field": "priority", "op": "at_least", "value": 1}]},
    {"conditions": [{"field": "minutes_open", "op": "at_least", "value": "soon"}]},
    {"actions": [{"type": "assign_team", "team_id": str(uuid.uuid4())}]},
])
def test_unsafe_or_broken_rules_are_refused(org, body):
    base = {"name": "Bad rule", "trigger_type": "ticket.created", "conditions": [], "actions": [{"type": "escalate"}]}
    r = org.owner.request("POST", "/automation/rules", json=base | body)
    assert r.status_code in (404, 422), r.text


def test_only_admins_edit_rules_and_testing_changes_nothing(org):
    r = rule(org, "Try", "ticket.created", [is_("priority", "low")], [{"type": "add_tag", "tag": "tested"}])
    org.manager.ok("GET", "/automation/rules")
    org.manager.fails("PATCH", f"/automation/rules/{r['id']}", 403, {"is_enabled": False})
    org.agent.fails("GET", "/automation/rules", 403)
    t = org.ticket(priority="high")
    x = org.owner.ok("POST", f"/automation/rules/{r['id']}/test", {"ticket_id": t["id"]})
    assert x["matches"] is False and x["conditions"][0]["actual"] == "high"
