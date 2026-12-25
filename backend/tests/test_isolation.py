"""One organization must never see or touch another's data."""
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from app.db.session import system_session, tenant_session
from app.models import TENANT_TABLES, Ticket


@pytest.fixture(scope="module")
def theirs(rival):
    t = rival.ticket(customer_contact_id=rival.contact)
    art = rival.owner.ok("POST", "/knowledge/articles", {"title": "Rival secrets", "content": "Private text", "visibility": "public"})
    rival.owner.ok("POST", f"/knowledge/articles/{art['id']}/publish")
    inc = rival.owner.ok("POST", "/incidents", {"title": "Rival outage", "description": "x", "severity": "sev2"})
    rule = rival.owner.ok("POST", "/automation/rules", {"name": "Rival rule", "trigger_type": "ticket.created", "actions": [{"type": "add_tag", "tag": "x"}]})
    pol = rival.owner.ok("GET", "/sla/policies")["items"][0]
    return {"ticket": t["id"], "article": art["id"], "incident": inc["id"], "rule": rule["id"], "policy": pol["id"]}


def test_reading_by_id_is_refused(org, rival, theirs):
    for url in (f"/tickets/{theirs['ticket']}", f"/tickets/{theirs['ticket']}/comments", f"/tickets/{theirs['ticket']}/events", f"/incidents/{theirs['incident']}", f"/customers/{rival.customer}",
                f"/customers/{rival.customer}/tickets", f"/customers/{rival.customer}/activity", f"/teams/{rival.team}", f"/agents/{rival.agent.id}", f"/knowledge/articles/{theirs['article']}", f"/sla/tickets/{theirs['ticket']}"):
        org.owner.fails("GET", url, 404)
    org.owner.fails("GET", f"/organizations/{rival.id}", 422)
    org.owner.fails("GET", f"/organizations/{rival.id}/members", 403)


def test_changing_by_id_is_refused(org, rival, theirs):
    org.owner.fails("PATCH", f"/tickets/{theirs['ticket']}", 404, {"subject": "Taken over"})
    org.owner.fails("DELETE", f"/tickets/{theirs['ticket']}", 404)
    org.owner.fails("POST", f"/tickets/{theirs['ticket']}/comments", 404, {"content": "hi"})
    org.owner.fails("PATCH", f"/automation/rules/{theirs['rule']}", 404, {"is_enabled": False})
    org.owner.fails("PATCH", f"/teams/{rival.team}", 404, {"name": "Mine"})
    org.owner.fails("PATCH", f"/agents/{rival.agent.id}", 422, {"role": "admin"})
    assert rival.owner.ok("GET", f"/tickets/{theirs['ticket']}")["subject"] == "Laptop screen flickers"


def test_lists_and_search_stay_inside(org, theirs):
    assert theirs["ticket"] not in [t["id"] for t in org.owner.ok("GET", "/tickets?page_size=100")["items"]]
    s = org.owner.ok("GET", "/search?q=rival")
    assert not any(s.values())
    assert org.owner.ok("POST", "/knowledge/search", {"query": "Rival secrets private text"})["items"] == []


def test_linking_to_foreign_records_is_refused(org, rival, theirs):
    t = org.ticket()
    for body in ({"category_id": rival.categories["Network"]}, {"customer_contact_id": rival.contact}, {"customer_id": rival.customer}):
        org.owner.fails("PATCH", f"/tickets/{t['id']}", 422, body)
    org.owner.fails("POST", f"/tickets/{t['id']}/assign", 422, {"agent_id": rival.agent.id})
    org.owner.fails("POST", f"/tickets/{t['id']}/assign", 422, {"team_id": rival.team})
    org.owner.fails("POST", f"/tickets/{t['id']}/merge", 404, {"into_ticket_id": theirs["ticket"]})


# The database refuses on its own, even if the API had a bug --------------------------------------------------

def test_every_tenant_table_has_a_policy(system):
    rows = dict(system.execute(text("SELECT c.relname, count(p.polname) FROM pg_class c LEFT JOIN pg_policy p ON p.polrelid = c.oid WHERE c.relrowsecurity GROUP BY 1")).all())
    assert not [t for t in [*TENANT_TABLES, "organizations", "users"] if not rows.get(t)]


def test_without_an_organization_nothing_is_visible(theirs):
    with system_session() as db:
        db.execute(text("SET LOCAL ROLE supportiq_app"))
        for t in TENANT_TABLES:
            assert db.execute(text(f"SELECT count(*) FROM {t}")).scalar() == 0, t


def test_query_without_a_filter_only_returns_own_rows(org, theirs):
    org.ticket()
    with org.db() as db:
        assert {str(o) for o in db.scalars(select(Ticket.organization_id))} == {org.id}


def test_database_refuses_foreign_inserts_and_references(org, rival, theirs):
    with org.db() as db, pytest.raises(ProgrammingError):
        db.execute(text("INSERT INTO tags (organization_id, name) VALUES (:o, 'x')"), {"o": rival.id})
    with system_session() as db, pytest.raises(IntegrityError):  # even the unrestricted role cannot cross organizations
        db.execute(text("UPDATE tickets SET customer_id = :c WHERE organization_id = :o"), {"c": rival.customer, "o": org.id})


def test_history_cannot_be_rewritten(org):
    org.ticket()
    for sql in ("DELETE FROM ticket_events", "UPDATE ticket_events SET event_type = 'x'", "DELETE FROM audit_logs", "UPDATE audit_logs SET action = 'x'"):
        with org.db() as db, pytest.raises(DBAPIError):
            db.execute(text(sql))


def test_tenant_queries_cannot_read_password_hashes(org):
    with tenant_session(uuid.UUID(org.id)) as db, pytest.raises(DBAPIError):
        db.execute(text("SELECT password_hash FROM users"))
