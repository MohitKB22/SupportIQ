import uuid
from concurrent.futures import ThreadPoolExecutor

from conftest import Client

from app.main import app

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


def test_create_sets_number_sla_and_team(org):
    a, b = org.ticket(category_id=org.categories["Network"], tags=["VPN", "vpn "]), org.ticket()
    assert int(b["ref"][4:]) > int(a["ref"][4:])
    assert a["status"] == "new" and a["team"]["id"] == org.team and a["tags"] == ["vpn"]
    assert {s["metric"] for s in a["sla"]} == {"response", "resolution"}


def test_numbers_are_unique_under_load(org):
    def make(_):
        c = Client(app)
        c.cookies.update(org.owner.cookies)
        return c.ok("POST", "/tickets", {"subject": "Parallel", "description": "x"})["ref"]
    with ThreadPoolExecutor(8) as ex:
        refs = list(ex.map(make, range(24)))
    assert len(set(refs)) == 24


def test_assignment_and_history(org):
    t = org.ticket(assigned_team_id=org.team)
    r = org.manager.ok("POST", f"/tickets/{t['id']}/assign", {"agent_id": org.agent.id, "team_id": org.team})
    assert r["agent"]["id"] == org.agent.id and r["status"] == "open"
    org.manager.ok("POST", f"/tickets/{t['id']}/assign", {"agent_id": org.manager.id, "team_id": org.team})
    types = [e["type"] for e in org.manager.ok("GET", f"/tickets/{t['id']}/events")["items"]]
    assert types[:4] == ["created", "assigned", "status_changed", "reassigned"]
    assert any(n["type"] == "ticket_assigned" and n["resource_id"] == t["id"] for n in org.agent.ok("GET", "/notifications")["items"])


def test_agents_take_tickets_but_do_not_assign_others(org):
    t = org.ticket(assigned_team_id=org.team)
    org.agent.fails("POST", f"/tickets/{t['id']}/assign", 403, {"agent_id": org.manager.id, "team_id": org.team})
    assert org.agent.ok("POST", f"/tickets/{t['id']}/assign", {"agent_id": org.agent.id, "team_id": org.team})["agent"]["id"] == org.agent.id


def test_agents_see_only_their_teams(org):
    t = org.ticket(assigned_team_id=org.team, subject="Secret of team one")
    org.agent.ok("GET", f"/tickets/{t['id']}")
    org.agent2.fails("GET", f"/tickets/{t['id']}", 404)
    assert t["id"] not in [x["id"] for x in org.agent2.ok("GET", "/tickets?page_size=100")["items"]]
    assert org.agent2.ok("GET", "/search?q=secret of team")["tickets"] == []


def test_status_transitions(org):
    t = org.ticket()
    url = f"/tickets/{t['id']}"
    org.owner.ok("PATCH", url, {"status": "in_progress"})
    assert org.owner.fails("PATCH", url, 409, {"status": "closed"})["code"] == "invalid_transition"
    r = org.owner.ok("POST", f"{url}/resolve", {"note": "Replaced the cable"})
    assert r["resolved_at"]
    assert org.owner.ok("POST", f"{url}/reopen")["resolved_at"] is None
    org.owner.ok("POST", f"{url}/resolve", {})
    org.owner.ok("POST", f"{url}/close")
    org.owner.fails("PATCH", url, 409, {"subject": "Changed"})
    org.owner.fails("POST", f"{url}/comments", 409, {"content": "late"})


def test_priority_change_is_recorded_and_moves_the_deadline(org):
    t = org.ticket(priority="low")
    r = org.owner.ok("PATCH", f"/tickets/{t['id']}", {"priority": "urgent"})
    due = lambda x: next(s["due_at"] for s in x["sla"] if s["metric"] == "resolution")  # noqa: E731
    assert due(r) < due(t)
    e = [e for e in org.owner.ok("GET", f"/tickets/{t['id']}/events")["items"] if e["type"] == "priority_changed"]
    assert e[0]["old"] == {"priority": "low"} and e[0]["new"] == {"priority": "urgent"}


# Customers ------------------------------------------------------------------------------------------------------------

def test_customer_never_sees_internal_notes(org):
    t = org.ticket(by=org.requester)
    url = f"/tickets/{t['id']}"
    org.owner.ok("POST", f"{url}/comments", {"content": "We are on it"})
    note = org.owner.ok("POST", f"{url}/comments", {"content": "INTERNAL-MARKER this customer complains a lot", "visibility": "internal"})
    f = org.owner.ok("POST", f"{url}/attachments", files={"file": ("INTERNAL-MARKER.png", PNG)}, data={"comment_id": note["id"]})
    for path in ("", "/comments", "/events"):
        assert "INTERNAL-MARKER" not in org.requester.request("GET", url + path).text
    assert len(org.requester.ok("GET", f"{url}/comments")["items"]) == 1
    org.requester.fails("GET", f"{url}/attachments/{f['id']}", 404)
    assert "INTERNAL-MARKER" not in org.requester.request("GET", "/notifications").text
    seen = org.requester.ok("GET", url)
    assert not {"agent", "team", "sla", "tags", "customer", "custom_fields"} & set(seen)


def test_customer_cannot_write_internal_notes(org):
    t = org.ticket(by=org.requester)
    assert org.requester.ok("POST", f"/tickets/{t['id']}/comments", {"content": "x", "visibility": "internal"})["visibility"] == "public"


def test_customer_sees_only_own_tickets(org):
    t = org.ticket(by=org.requester)
    org.requester2.fails("GET", f"/tickets/{t['id']}", 404)
    org.requester2.fails("POST", f"/tickets/{t['id']}/comments", 404, {"content": "hello"})
    assert t["id"] not in [x["id"] for x in org.requester2.ok("GET", "/tickets?page_size=100")["items"]]


def test_customer_cannot_reach_staff_areas(org):
    for url in ("/customers", "/incidents", "/agents", "/teams", "/sla/policies", "/automation/rules", "/analytics/dashboard", "/analytics/tickets", "/audit-logs", "/integrations", "/billing", "/roles", "/ai/status", f"/organizations/{org.id}"):
        org.requester.fails("GET", url, 403)
    t = org.ticket(by=org.requester)
    for method, path, body in (("PATCH", "", {"priority": "urgent"}), ("DELETE", "", None), ("POST", "/assign", {"agent_id": None}), ("POST", "/resolve", {}), ("POST", "/merge", {"into_ticket_id": t["id"]})):
        org.requester.fails(method, f"/tickets/{t['id']}{path}", 403, body)
    org.requester.fails("GET", "/tickets/export", 403)


def test_customer_cannot_set_handling_fields(org):
    t = org.ticket(by=org.requester, priority="urgent", assigned_agent_membership_id=org.agent.id, assigned_team_id=org.other_team, tags=["vip"])
    seen = org.owner.ok("GET", f"/tickets/{t['id']}")
    assert seen["agent"] is None and seen["tags"] == [] and seen["priority"] == "high" and seen["source"] == "portal"


def test_customer_reply_reopens_a_waiting_ticket(org):
    t = org.ticket(by=org.requester)
    org.owner.ok("PATCH", f"/tickets/{t['id']}", {"status": "pending_customer"})
    org.requester.ok("POST", f"/tickets/{t['id']}/comments", {"content": "Here is the screenshot"})
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["status"] == "open"


# Files ---------------------------------------------------------------------------------------------------------------

def test_attachment_rules(org):
    t = org.ticket(by=org.requester)
    url = f"/tickets/{t['id']}/attachments"
    f = org.requester.ok("POST", url, files={"file": ("../../shot.png", PNG)})
    assert f["name"] == "shot.png"
    r = org.agent.request("GET", f"{url}/{f['id']}")
    assert r.content == PNG and r.headers["content-disposition"].startswith("attachment")
    org.requester2.fails("GET", f"{url}/{f['id']}", 404)
    for name, data in (("evil.exe", b"MZ"), ("page.html", b"<script>"), ("fake.png", b"<script>alert(1)</script>"), ("empty.txt", b""), ("bin.txt", b"a\x00b"), ("x.svg", b"<svg/>")):
        org.requester.fails("POST", url, 422, files={"file": (name, data)})
    org.requester.fails("POST", url, 422, files={"file": ("big.png", PNG + b"0" * (10 * 1024 * 1024))})


# Lists -----------------------------------------------------------------------------------------------------------------

def test_search_filter_sort_and_paging(org):
    word = uuid.uuid4().hex[:8]
    ids = [org.ticket(subject=f"{word} number {i}", priority=p)["id"] for i, p in enumerate(["low", "urgent", "medium"])]
    r = org.owner.ok("GET", f"/tickets?q={word}&sort=priority&page_size=2")
    assert r["total"] == 3 and [x["priority"] for x in r["items"]] == ["urgent", "medium"]
    assert org.owner.ok("GET", f"/tickets?q={word}&priority=low&priority=urgent")["total"] == 2
    ref = org.owner.ok("GET", f"/tickets/{ids[0]}")["ref"]
    assert [x["id"] for x in org.owner.ok("GET", f"/tickets?q={ref}")["items"]] == [ids[0]]
    org.owner.ok("GET", "/tickets?q=%27%3B DROP TABLE tickets%3B--")
    org.owner.fails("GET", "/tickets?sort=password", 422)


def test_bulk_update_reports_each_failure(org):
    a, b = org.ticket(), org.ticket()
    org.owner.ok("POST", f"/tickets/{b['id']}/resolve", {})
    r = org.owner.ok("POST", "/tickets/bulk", {"ids": [a["id"], b["id"], str(uuid.uuid4())], "status": "pending_customer"})
    assert r["updated"] == 1 and len(r["failed"]) == 2


def test_export_is_safe_for_spreadsheets(org):
    org.ticket(subject='=HYPERLINK("http://evil","x")')
    r = org.manager.request("GET", "/tickets/export")
    assert r.status_code == 200 and "\"'=HYPERLINK" in r.text
    org.agent.fails("GET", "/tickets/export", 403)


def test_merge_keeps_both_histories(org):
    a, b = org.ticket(subject="Duplicate one", customer_contact_id=org.contact), org.ticket(subject="Original", customer_contact_id=org.contact)
    org.owner.ok("POST", f"/tickets/{a['id']}/comments", {"content": "Detail from the duplicate"})
    org.agent.fails("POST", f"/tickets/{a['id']}/merge", 403, {"into_ticket_id": b["id"]})
    org.owner.ok("POST", f"/tickets/{a['id']}/merge", {"into_ticket_id": b["id"]})
    src, dst = org.owner.ok("GET", f"/tickets/{a['id']}"), org.owner.ok("GET", f"/tickets/{b['id']}")
    assert src["status"] == "closed" and src["linked"][0]["kind"] == "duplicate_of" and dst["linked"][0]["kind"] == "has_duplicate"
    assert any("Detail from the duplicate" in c["content"] for c in org.owner.ok("GET", f"/tickets/{b['id']}/comments")["items"])
    assert any(e["type"] == "merged_in" for e in org.owner.ok("GET", f"/tickets/{b['id']}/events")["items"])


def test_archive_hides_the_ticket(org):
    t = org.ticket()
    org.manager.fails("DELETE", f"/tickets/{t['id']}", 403)
    org.owner.ok("DELETE", f"/tickets/{t['id']}", status=204)
    org.owner.fails("GET", f"/tickets/{t['id']}", 404)


def test_mention_notifies(org):
    t = org.ticket(assigned_team_id=org.team)
    name = org.agent.me["user"]["full_name"]
    org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": f"Please look, @{name}", "visibility": "internal"})
    assert org.agent.ok("GET", "/notifications?type=mention")["items"][0]["resource_id"] == t["id"]


def test_custom_fields_are_validated(org):
    t = org.ticket()
    org.owner.fails("PATCH", f"/tickets/{t['id']}", 422, {"custom_fields": {"anything": 1}})
    assert org.owner.ok("PATCH", f"/tickets/{t['id']}", {"custom_fields": {"handling_minutes": 30}})["custom_fields"] == {"handling_minutes": 30}
