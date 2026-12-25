import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from app.ai import tools
from app.ai.provider import ToolCall, Turn, set_provider
from app.api.deps import load_actor
from app.models import AiAnalysis

VPN = {"subject": "Cannot reach the office VPN", "description": "My laptop cannot connect to the office VPN, and I have an important client meeting in 30 minutes."}


class Fake:
    """Stands in for Claude or OpenAI and plays back scripted answers."""
    name, model = "anthropic", "test-model"

    def __init__(self, turns=(), answer=None):
        self.turns, self.answer, self.seen = list(turns), answer or {}, []

    def structured(self, system, user, schema):
        self.seen.append((system, user))
        return schema.model_validate(self.answer)

    def chat(self, system, history, tools):
        self.seen.append((system, [dict(h) for h in history], tools))
        return self.turns.pop(0)


@pytest.fixture(scope="module")
def library(org):
    ids = {}
    for title, text, vis in (("Fix VPN connections", "## Steps\n\n1. Restart the VPN client.\n2. Switch the VPN to SSL mode.", "public"), ("VPN gateway runbook", "INTERNAL-ONLY restart the vpn gateway from the console.", "internal"), ("Draft about VPN", "DRAFT-ONLY vpn text", "public")):
        a = org.owner.ok("POST", "/knowledge/articles", {"title": title, "content": text, "visibility": vis})
        ids[title] = a["id"]
        if "Draft" not in title:
            org.owner.ok("POST", f"/knowledge/articles/{a['id']}/publish")
    return ids


def test_classification_is_saved_for_every_new_ticket(org):
    t = org.ticket(**VPN)
    c = org.owner.ok("GET", f"/ai/tickets/{t['id']}")["classification"]
    p = {x["field"]: x for x in c["predictions"]}
    assert p["category"]["value"] == "Network" and p["priority"]["value"] == "high" and p["ticket_type"]["value"] == "incident" and p["sentiment"]["value"] == "negative" and p["team"]["value"] == "Technical Support"
    assert all(x["explanation"] for x in p.values()) and 0 < p["category"]["confidence"] <= 1
    assert c["provider"] == "local-rules" and c["is_model"] is False and c["created_at"]
    # A prediction is only a suggestion. The ticket did not change.
    assert t["priority"] == "medium" and t["category"] is None


def test_review_applies_accepted_fields_once(org):
    t = org.ticket(**VPN)
    c = org.owner.ok("GET", f"/ai/tickets/{t['id']}")["classification"]
    r = org.owner.ok("POST", "/ai/feedback", {"analysis_id": c["id"], "decisions": {"category": "accepted", "priority": "rejected"}})
    now = org.owner.ok("GET", f"/tickets/{t['id']}")
    assert now["category"]["name"] == "Network" and now["priority"] == "medium"
    assert r["decisions"] == {"category": "accepted", "priority": "rejected"}
    org.owner.fails("POST", "/ai/feedback", 409, {"analysis_id": c["id"], "decisions": {"priority": "accepted"}})
    with org.db() as db:
        assert db.get(AiAnalysis, uuid.UUID(c["id"])).accepted_by_membership_id == uuid.UUID(org.owner.me["membership"]["id"])


def test_automatic_apply_is_opt_in_and_never_sets_priority(org):
    org.owner.ok("PUT", f"/organizations/{org.id}", {"ai_auto_apply": {"enabled": True, "min_confidence": 0.5}})
    try:
        t = org.owner.ok("GET", f"/tickets/{org.ticket(**VPN)['id']}")
        assert t["category"]["name"] == "Network" and t["priority"] == "medium"
    finally:
        org.owner.ok("PUT", f"/organizations/{org.id}", {"ai_auto_apply": {"enabled": False}})


def test_unknown_values_from_a_model_are_dropped(org):
    g = lambda v: {"value": v, "confidence": 0.9, "explanation": "Because"}  # noqa: E731
    set_provider(Fake(answer={"category": g("Quantum"), "ticket_type": g("incident"), "priority": g("super"), "sentiment": g("neutral"), "team": g("Nobody"), "urgency": g("high"), "tags": ["a"], "summary": "s"}))
    t = org.ticket()
    fields = {p["field"] for p in org.owner.ok("GET", f"/ai/tickets/{t['id']}")["classification"]["predictions"]}
    assert fields == {"ticket_type", "sentiment", "urgency", "tags"}


def test_suggestions_cite_real_sources(org, library):
    old = org.ticket(subject="VPN will not connect from home", description="vpn error")
    org.owner.ok("POST", f"/tickets/{old['id']}/resolve", {"note": "Opened port 500 on the router"})
    t = org.ticket(**VPN)
    r = org.owner.ok("POST", "/ai/suggest-resolution", {"ticket_id": t["id"]})
    kinds = {s["kind"] for s in r["sources"]}
    assert kinds == {"article", "ticket"}
    ids = {s["id"] for s in r["sources"]}
    assert r["actions"] and all(set(a["sources"]) <= ids for a in r["actions"])
    assert "DRAFT-ONLY" not in json.dumps(r) and any(a["basis"] == "historical" for a in r["actions"])


def test_invented_citations_are_downgraded(org, library):
    p = lambda text, basis, *s: {"text": text, "basis": basis, "sources": list(s)}  # noqa: E731
    set_provider(Fake(answer={"summary": "s", "possible_causes": [p("Made up history", "historical", "T99"), p("From the article", "knowledge_base", "K1")], "steps": [p("Policy says so", "knowledge_base")], "missing_information": [], "draft_reply": "Hello"}))
    t = org.ticket(**VPN)
    set_provider(Fake(answer={"summary": "s", "possible_causes": [p("Made up history", "historical", "T99"), p("From the article", "knowledge_base", "K1")], "steps": [p("Policy says so", "knowledge_base")], "missing_information": [], "draft_reply": "Hello"}))
    a = org.owner.ok("POST", "/ai/suggest-resolution", {"ticket_id": t["id"]})["actions"]
    assert [x["basis"] for x in a] == ["hypothesis", "knowledge_base", "hypothesis"] and a[0]["sources"] == []


def test_customers_only_find_public_published_articles(org, library):
    r = org.requester.request("POST", "/knowledge/search", json={"query": "vpn gateway restart"})
    assert r.status_code == 200 and "Fix VPN" in r.text and "INTERNAL-ONLY" not in r.text and "DRAFT-ONLY" not in r.text
    assert [a["title"] for a in org.requester.ok("GET", "/knowledge/articles")["items"]] == ["Fix VPN connections"]
    org.requester.fails("GET", f"/knowledge/articles/{library['VPN gateway runbook']}", 404)
    assert any("INTERNAL-ONLY" in x["passage"] for x in org.agent.ok("POST", "/knowledge/search", {"query": "vpn gateway restart"})["items"])


def test_article_search_puts_the_best_match_first(org):
    """The off-topic article is newer, so sorting by date would show it first."""
    def publish(title, content):
        x = org.owner.ok("POST", "/knowledge/articles", {"title": title, "content": content, "visibility": "public"})
        org.owner.ok("POST", f"/knowledge/articles/{x['id']}/publish")
    publish("Quokka tunnel drops", "Restart the quokka tunnel client when the tunnel drops.")
    publish("Clean the fuser", "Do this every month. It takes a few minutes. The quokka logo is on the lid.")
    find = lambda **q: [x["title"] for x in org.requester.ok("GET", "/knowledge/articles", params=q)["items"]]  # noqa: E731
    assert find(q="quokka") == ["Quokka tunnel drops", "Clean the fuser"]
    assert find(q="My quokka tunnel drops every few minutes", suggest=True) == ["Quokka tunnel drops"]
    assert find(q="the and of", suggest=True) == []


def test_unpublishing_removes_an_article_from_search(org):
    a = org.owner.ok("POST", "/knowledge/articles", {"title": "Zeppelin mooring guide", "content": "zeppelin mooring", "visibility": "public"})
    find = lambda: org.owner.ok("POST", "/knowledge/search", {"query": "zeppelin"})["items"]  # noqa: E731
    org.owner.ok("POST", f"/knowledge/articles/{a['id']}/publish")
    assert find()
    org.owner.ok("POST", f"/knowledge/articles/{a['id']}/archive")
    assert not find()


def test_article_versions_and_permissions(org):
    a = org.agent.ok("POST", "/knowledge/articles", {"title": "How to dock", "content": "Version one"})
    org.agent.ok("PATCH", f"/knowledge/articles/{a['id']}", {"content": "Version two"})
    org.agent.fails("POST", f"/knowledge/articles/{a['id']}/publish", 403)
    org.manager.ok("POST", f"/knowledge/articles/{a['id']}/publish")
    org.agent.fails("PATCH", f"/knowledge/articles/{a['id']}", 403, {"content": "Sneaky"})
    r = org.manager.ok("POST", f"/knowledge/articles/{a['id']}/restore/1")
    assert r["content"] == "Version one" and r["version"] == 3


# Tools ------------------------------------------------------------------------------------------------------------------

def test_tool_loop_reads_real_data_and_proposes_changes(org):
    t = org.ticket(**VPN)
    fake = Fake([Turn("", [ToolCall("1", "get_ticket_details", {"ticket_id": t["id"]})]), Turn("", [ToolCall("2", "update_ticket_status", {"ticket_id": t["id"], "status": "in_progress"})]), Turn("Waiting for your approval.")])
    set_provider(fake)
    r = org.owner.ok("POST", "/ai/chat", {"messages": [{"role": "user", "text": "Start work on this"}], "ticket_id": t["id"]})
    assert "client meeting" in fake.seen[1][1][-1]["text"] and "<data>" in fake.seen[1][1][-1]["text"]
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["status"] == "new"  # nothing happened yet
    token = r["pending"][0]["token"]
    assert "New to In progress" in r["pending"][0]["summary"]
    org.manager.fails("POST", "/ai/approve", 403, {"token": token})  # only the person who was asked
    org.owner.ok("POST", "/ai/approve", {"token": token})
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["status"] == "in_progress"
    org.owner.fails("POST", "/ai/approve", 409, {"token": token})  # and only once
    log = org.owner.ok("GET", "/audit-logs?action=ai.tool&page_size=100")["items"]
    assert {"get_ticket_details", "update_ticket_status"} <= {x["meta"]["tool"] for x in log}


def call(org, who, name, args, approved=False):
    with org.db() as db:
        a = load_actor(db, uuid.UUID(org.id), member=uuid.UUID(who.me["membership"]["id"]))
        r = tools.run(a, name, args, approved)
        db.commit()
        return r


def test_tools_respect_the_persons_access(org, rival):
    mine, theirs = org.ticket(assigned_team_id=org.team), rival.ticket()
    assert "error" in call(org, org.agent2, "get_ticket_details", {"ticket_id": mine["id"]})
    assert "error" in call(org, org.owner, "get_ticket_details", {"ticket_id": theirs["id"]})
    assert "error" in call(org, org.owner, "get_customer_details", {"customer_id": rival.customer})
    assert "error" in call(org, org.requester, "search_tickets", {"query": "vpn"})
    assert "error" in call(org, org.agent2, "update_ticket_status", {"ticket_id": mine["id"], "status": "resolved"}, approved=True)


def test_tools_validate_input_and_workflow(org):
    t = org.ticket()
    assert "error" in call(org, org.owner, "search_tickets", {"query": "x", "organization_id": str(uuid.uuid4())})
    assert "error" in call(org, org.owner, "get_ticket_details", {"ticket_id": "1 OR 1=1"})
    assert "error" in call(org, org.owner, "drop_tables", {})
    assert "cannot go from New to Closed" in call(org, org.owner, "update_ticket_status", {"ticket_id": t["id"], "status": "closed"})["error"]


def test_every_listed_tool_works(org, library):
    t = org.ticket(**VPN, category_id=org.categories["Network"], customer_contact_id=org.contact)
    args = {"get_customer_details": {"customer_id": org.customer}, "get_agent_availability": {"team_id": org.team}, "get_team_workload": {"team_id": org.team}, "search_tickets": {"query": "vpn"}, "search_knowledge_base": {"query": "vpn"},
            "add_internal_note": {"ticket_id": t["id"], "content": "Note"}, "update_ticket_status": {"ticket_id": t["id"], "status": "open"}, "create_ticket_from_conversation": {"subject": "From chat", "description": "Text"}}
    for name in tools.TOOLS:
        r = call(org, org.owner, name, args.get(name, {"ticket_id": t["id"]}), approved=True)
        assert "error" not in r, (name, r)


def test_chat_without_a_key_answers_from_the_database(org, library):
    t = org.ticket(**VPN)
    ask = lambda q, **k: org.owner.ok("POST", "/ai/chat", {"messages": [{"role": "user", "text": q}], **k})  # noqa: E731
    r = ask("How can I resolve this VPN connection issue?", ticket_id=t["id"])
    assert "SSL mode" in r["text"] and r["sources"] and r["is_model"] is False
    assert t["ref"] in ask("Show tickets about VPN")["text"]
    assert "Technical Support" in ask("What is the team workload?")["text"]
    assert "Resolution" in ask("When is the SLA deadline?", ticket_id=t["id"])["text"]


def test_requesters_cannot_use_ai(org):
    org.requester.fails("POST", "/ai/chat", 403, {"messages": [{"role": "user", "text": "hi"}]})


# MCP --------------------------------------------------------------------------------------------------------------------------

def test_mcp_tools_need_a_valid_token(org, rival, monkeypatch):
    from mcp import Client as McpClient

    from app.mcp.server import server
    t, foreign = org.ticket(**VPN), rival.ticket()
    tok = org.owner.ok("POST", "/integrations/tokens", {"name": "Test client"})

    async def session(fn):
        async with McpClient(server) as c:
            return await fn(c)

    def use(name, **args):
        return asyncio.run(session(lambda c: c.call_tool(name, args))).content[0].text
    names = {x.name for x in asyncio.run(session(lambda c: c.list_tools())).tools}
    assert names == {n for n, v in tools.TOOLS.items() if v.mcp} and not any(tools.TOOLS[n].changes for n in names)
    monkeypatch.setenv("SUPPORTIQ_API_TOKEN", "siq_wrong")
    assert "not valid" in use("search_tickets", query="vpn")
    monkeypatch.setenv("SUPPORTIQ_API_TOKEN", tok["token"])
    assert t["ref"] in use("get_ticket_details", ticket_id=t["id"])
    assert "does not exist" in use("get_ticket_details", ticket_id=foreign["id"])
    org.owner.ok("DELETE", f"/integrations/tokens/{tok['id']}")
    assert "not valid" in use("search_tickets", query="vpn")


def test_token_is_stored_only_as_a_hash(org):
    from app.models import ApiToken
    raw = org.owner.ok("POST", "/integrations/tokens", {"name": "Hash check"})["token"]
    with org.db() as db:
        assert raw not in list(db.scalars(select(ApiToken.token_hash)))


