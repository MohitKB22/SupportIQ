import json
import threading
import time
import uuid
from datetime import timedelta

import pytest
import uvicorn
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from app.core.security import now
from app.main import app
from app.models import CsatSurvey, SlaClock, Ticket


# Incidents ----------------------------------------------------------------------------------------------------------------

def test_incident_lifecycle(org):
    t = org.ticket()
    i = org.manager.ok("POST", "/incidents", {"title": "Core switch down", "description": "No network", "severity": "sev1", "ticket_ids": [t["id"]], "team_id": org.team})
    url = f"/incidents/{i['id']}"
    assert i["status"] == "detected" and any(n["resource_id"] == i["id"] for n in org.owner.ok("GET", "/notifications?type=critical_incident")["items"])
    org.agent.fails("PATCH", url, 403, {"status": "investigating"})
    org.manager.fails("PATCH", url, 409, {"status": "closed"})
    org.manager.fails("PATCH", url, 422, {"status": "resolved"})  # needs resolution notes
    org.manager.ok("PATCH", url, {"status": "identified", "owner_membership_id": org.manager.id})
    org.agent.ok("POST", f"{url}/escalate", {"reason": "Customers are calling"})
    org.manager.ok("POST", f"{url}/resolve", {"reason": "Replaced the switch"})
    org.manager.fails("PATCH", url, 422, {"status": "closed"})  # SEV-1 needs a root cause
    r = org.manager.ok("PATCH", url, {"root_cause": "Power supply failed", "status": "closed"})
    kinds = [u["kind"] for u in r["timeline"]]
    assert {"created", "ticket", "owner", "escalated", "status", "root_cause"} <= set(kinds) and r["tickets"][0]["id"] == t["id"]
    org.manager.fails("PATCH", url, 409, {"title": "Edited"})
    pdf = org.manager.request("GET", f"{url}/report.pdf")
    assert pdf.content.startswith(b"%PDF") and len(pdf.content) > 1500


# People ----------------------------------------------------------------------------------------------------------------------

def test_role_limits(org):
    admin_id, owner_id = org.admin.id, org.owner.me["membership"]["id"]
    org.admin.fails("PATCH", f"/agents/{owner_id}", 403, {"role": "agent"})
    org.admin.fails("POST", "/agents/invite", 403, {"full_name": "New Owner", "email": "x@example.com", "role": "owner"})
    org.admin.fails("PATCH", f"/agents/{admin_id}", 409, {"role": "agent"})
    org.manager.fails("PATCH", f"/agents/{org.agent.id}", 403, {"role": "admin"})
    org.agent.fails("POST", "/agents/invite", 403, {"full_name": "A B", "email": "y@example.com", "role": "agent"})
    org.admin.fails("GET", "/billing", 403)


def test_deactivated_person_loses_access_at_once(org):
    p = org.join("agent")
    p.ok("GET", "/tickets")
    org.owner.ok("PATCH", f"/agents/{p.id}", {"status": "inactive"})
    p.fails("GET", "/tickets", 401)
    p.fails("POST", "/auth/refresh", 401)
    org.owner.fails("POST", f"/tickets/{org.ticket()['id']}/assign", 422, {"agent_id": p.id})


def test_role_change_applies_to_the_next_request(org):
    p = org.join("agent")
    p.fails("GET", "/analytics/tickets", 403)
    org.owner.ok("PATCH", f"/agents/{p.id}", {"role": "manager"})
    p.ok("GET", "/analytics/tickets")


def test_custom_role_permissions(org):
    org.manager.fails("PUT", "/roles/agent", 403, {"permissions": []})
    org.owner.fails("PUT", "/roles/agent", 422, {"permissions": ["billing.manage"]})
    org.owner.fails("PUT", "/roles/admin", 422, {"permissions": []})
    before = next(r for r in org.owner.ok("GET", "/roles")["roles"] if r["role"] == "agent")["permissions"]
    org.owner.ok("PUT", "/roles/agent", {"permissions": [*before, "ticket.export"]})
    assert org.agent.request("GET", "/tickets/export").status_code == 200
    org.owner.ok("PUT", "/roles/agent", {"permissions": before})
    org.agent.fails("GET", "/tickets/export", 403)


def test_seat_limit(rival):
    used = rival.owner.ok("GET", "/billing")["seats_used"]
    assert used == 5
    rival.owner.ok("PUT", "/billing", {"plan": "starter"})
    e = rival.owner.fails("POST", "/agents/invite", 409, {"full_name": "One Too Many", "email": f"{uuid.uuid4().hex}@example.com", "role": "agent"})
    assert e["code"] == "seat_limit"
    rival.owner.ok("PUT", "/billing", {"plan": "enterprise"})


def test_teams(org):
    t = org.owner.ok("POST", "/teams", {"name": "Night shift", "team_lead_membership_id": org.agent.id})["id"]
    org.owner.fails("POST", "/teams", 409, {"name": "Night shift"})
    org.owner.fails("POST", f"/teams/{t}/members", 422, {"membership_ids": [org.requester.id]})
    org.owner.ok("POST", f"/teams/{t}/members", {"membership_ids": [org.manager.id]})
    d = org.owner.ok("GET", f"/teams/{t}")
    assert [m["id"] for m in d["members"]] == [org.manager.id] and d["team_lead_membership_id"] is None


# Customers --------------------------------------------------------------------------------------------------------------------

def test_customers(org):
    c = org.manager.ok("POST", "/customers", {"company_name": "Zebra Traders", "industry": "Retail"})["id"]
    org.agent.fails("PATCH", f"/customers/{c}", 403, {"notes": "x"})
    org.manager.ok("POST", f"/customers/{c}/contacts", {"name": "Zed Zebra", "email": "zed@zebra.example.com", "is_primary": True})
    org.manager.fails("POST", f"/customers/{c}/contacts", 409, {"name": "Copy", "email": "zed@zebra.example.com"})
    assert [x["id"] for x in org.agent.ok("GET", "/customers?q=zed@zebra")["items"]] == [c]
    org.manager.ok("PATCH", f"/customers/{c}", {"account_status": "inactive"})
    d = org.agent.ok("GET", f"/customers/{c}")
    assert d["account_status"] == "inactive" and d["contacts"][0]["name"] == "Zed Zebra" and d["metrics"]["total"] == 0


# Analytics -----------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def ledger():
    """A separate organization with numbers small enough to check by hand."""
    from conftest import Org

    from app.core.redis import client
    client.flushdb()
    o = Org()
    at = now() - timedelta(days=2)
    # hours to first reply, hours to resolve, priority (targets: high 1 h / 8 h), rating
    plan = [(0.5, 4, "high", 5), (2, 6, "high", 3), (0.5, 10, "high", None), (None, None, "low", None)]
    for reply, done, pr, rating in plan:
        t = o.ticket(priority=pr, customer_contact_id=o.contact, assigned_agent_membership_id=o.agent.id if done else None, assigned_team_id=o.team, category_id=o.categories["Network"])
        with o.db() as db:
            row = db.get(Ticket, uuid.UUID(t["id"]))
            row.created_at = at
            for c in db.query(SlaClock).filter(SlaClock.ticket_id == row.id):
                c.started_at, c.due_at = at, at + timedelta(seconds=c.target_seconds)
                h = reply if c.metric_type == "response" else done
                if h:
                    c.completed_at = at + timedelta(hours=h)
                    c.breached_at = c.due_at if c.completed_at > c.due_at else None
            if done:
                row.status, row.first_responded_at, row.resolved_at = "resolved", at + timedelta(hours=reply), at + timedelta(hours=done)
                row.custom_fields = {"handling_minutes": 30}
            if rating:
                db.add(CsatSurvey(organization_id=row.organization_id, ticket_id=row.id, rating=rating, submitted_at=now() - timedelta(hours=1)))
            db.commit()
    return o


def test_numbers_match_a_hand_count(ledger):
    k = ledger.owner.ok("GET", "/analytics/dashboard?period=7d")["kpis"]
    assert (k["total"], k["open"], k["unassigned"], k["resolved"]) == (4, 1, 1, 3)
    assert k["avg_resolution_seconds"] == pytest.approx((4 + 6 + 10) / 3 * 3600, abs=1) and k["avg_response_seconds"] == pytest.approx(3600, abs=1)
    assert k["sla_breaches"] == 2 and k["csat"] == 4.0
    s = ledger.owner.ok("GET", "/analytics/sla?period=7d")
    assert s["response"] == {"total": 3, "breached": 1, "compliance": 66.7} and s["resolution"] == {"total": 3, "breached": 1, "compliance": 66.7}
    assert s["compliance"] == 66.7


def test_trend_adds_up_and_periods_filter(ledger):
    d = ledger.owner.ok("GET", "/analytics/tickets?period=7d")
    assert sum(x["created"] for x in d["volume"]) == 4 == d["created"] and sum(x["resolved"] for x in d["volume"]) == 3 and len(d["volume"]) == 7
    assert d["by_category"] == [{"name": "Network", "value": 4}]
    today = ledger.owner.ok("GET", "/analytics/tickets?period=today")
    assert today["created"] == 0 and today["open"] == 1
    assert ledger.owner.ok("GET", f"/analytics/tickets?period=7d&team_id={ledger.other_team}")["created"] == 0
    ledger.owner.fails("GET", "/analytics/tickets?period=custom&start=2026-02-01&end=2026-01-01", 422)


def test_agent_report(ledger):
    a = next(x for x in ledger.owner.ok("GET", "/analytics/agents?period=7d")["agents"] if x["id"] == ledger.agent.id)
    assert (a["assigned"], a["resolved"], a["open"], a["csat"], a["sla"]) == (3, 3, 0, 4.0, 66.7)


def test_cost_only_when_configured(ledger):
    b = lambda: ledger.owner.ok("GET", "/analytics/tickets?period=7d")["business"]  # noqa: E731
    assert b()["cost_total"] is None and b()["cost_configured"] is False
    ledger.owner.ok("PUT", f"/organizations/{ledger.id}", {"cost_per_hour": 600, "currency": "INR"})
    assert b()["cost_total"] == 900 and b()["cost_per_ticket"] == 300


def test_exports_agree_with_the_screen(ledger):
    for name in ("tickets", "sla", "agents", "customers"):
        csv = ledger.owner.request("GET", f"/analytics/{name}/export?format=csv&period=7d")
        pdf = ledger.owner.request("GET", f"/analytics/{name}/export?format=pdf&period=7d")
        assert csv.status_code == 200 and pdf.content.startswith(b"%PDF"), name
    assert "Response,3,1,66.7" in ledger.owner.request("GET", "/analytics/sla/export?format=csv&period=7d").text


# Notifications ---------------------------------------------------------------------------------------------------------------------

def test_read_state_and_preferences(org):
    p = org.join("agent", [org.team])
    org.ticket(assigned_team_id=org.team, assigned_agent_membership_id=p.id)
    n = p.ok("GET", "/notifications")
    assert n["unread"] == 1
    org.agent.ok("PATCH", f"/notifications/{n['items'][0]['id']}/read")  # someone else's: no effect
    assert p.ok("GET", "/notifications")["unread"] == 1
    p.ok("PATCH", f"/notifications/{n['items'][0]['id']}/read")
    assert p.ok("GET", "/notifications")["unread"] == 0
    p.ok("PUT", "/notifications/preferences", {"ticket_assigned": {"app": False, "email": False}})
    org.ticket(assigned_team_id=org.team, assigned_agent_membership_id=p.id)
    assert p.ok("GET", "/notifications")["total"] == 1


@pytest.fixture(scope="module")
def live():
    """A real server on a real port, because WebSockets behave differently in-process."""
    server = uvicorn.Server(uvicorn.Config(app, port=8971, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    while not server.started:
        time.sleep(0.05)
    yield "ws://127.0.0.1:8971"
    server.should_exit = True
    th.join(5)


def test_websocket_delivers_and_guards(org, rival, live):
    t = org.ticket(by=org.requester)
    pas = lambda c: c.ok("POST", "/auth/ws-ticket")["ticket"]  # noqa: E731
    with connect(f"{live}/ws/notifications?ticket={pas(org.agent)}") as ws:
        assert json.loads(ws.recv(5))["type"] == "ready"
        org.owner.ok("POST", f"/tickets/{t['id']}/assign", {"agent_id": org.agent.id, "team_id": org.team})
        m = json.loads(ws.recv(5))
        assert m["kind"] == "ticket_assigned" and m["message"] == "Laptop screen flickers"
    with connect(f"{live}/ws/tickets/{t['id']}?ticket={pas(org.requester)}") as ws:
        assert json.loads(ws.recv(5))["type"] == "ready"
        org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "secret", "visibility": "internal"})
        with pytest.raises(TimeoutError):  # an internal note is not even announced
            ws.recv(0.5)
        org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "hello"})
        assert ws.recv(5) == '{"type":"ticket_changed"}'
    used = pas(org.agent)
    with connect(f"{live}/ws/notifications?ticket={used}"):
        pass
    for path in (f"/ws/notifications?ticket={used}", "/ws/notifications?ticket=x", "/ws/notifications", f"/ws/tickets/{t['id']}?ticket={pas(rival.owner)}", f"/ws/tickets/{t['id']}?ticket={pas(org.requester2)}"):
        with pytest.raises(InvalidStatus), connect(live + path):
            pass


def test_one_process_can_serve_the_browser_app(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core import errors
    from app.main import serve_browser_app

    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<title>App</title>")
    (site / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("secret")
    small = FastAPI()
    errors.install(small)
    serve_browser_app(small, site)
    c = TestClient(small)
    r = c.get("/tickets/123")
    assert r.status_code == 200 and "<title>App" in r.text and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/favicon.svg").text == "<svg/>"
    assert c.get("/api/v1/nothing").status_code == 404
    assert "secret" not in c.get("/%2e%2e/secret.txt").text
