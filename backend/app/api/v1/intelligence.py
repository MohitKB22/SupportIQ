"""Knowledge base, AI and automation."""
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import ValidationError
from sqlalchemy import select

from app.ai import assistant, provider, rag, tools
from app.api.deps import Me, Page, Size, need
from app.api.v1 import shapes
from app.automation import engine
from app.core.errors import Conflict, Forbidden, Invalid
from app.core.redis import rate_limit
from app.models import AiAnalysis, Article, ArticleVersion, AutomationRule, AutomationRun, Membership, Team, Ticket, TicketCategory
from app.schemas import ApproveIn, ArticleIn, ArticlePatch, ChatIn, FeedbackIn, RuleIn, RulePatch, SearchIn, SuggestIn, TicketRef
from app.services import knowledge
from app.services import tickets as svc
from app.services.common import Actor, audit, fetch, page_of

router = APIRouter()

# Knowledge ------------------------------------------------------------------------------------------------


@router.get("/knowledge/articles", tags=["Knowledge"])
def articles(a: Me, q: str | None = Query(None, max_length=200), status: Literal["draft", "published", "archived"] | None = None,
             visibility: Literal["internal", "public"] | None = None, category_id: uuid.UUID | None = None, suggest: bool = False,
             page: Page = 1, page_size: Size = 25):
    """With `q`, the best match comes first. `suggest` reads `q` as a described problem, not as exact search words."""
    s = knowledge.visible(a)
    if q and q.strip():
        s = knowledge.suggest_filter(a, s, q.strip()) if suggest else knowledge.search_filter(s, q.strip())
    for col, v in ((Article.status, status), (Article.visibility, visibility), (Article.category_id, category_id)):
        s = s.where(col == v) if v else s
    r = page_of(a.db, s.order_by(Article.updated_at.desc()), page, page_size)
    return r | {"items": [shapes.article(x) for x in r["items"]]}


@router.post("/knowledge/articles", status_code=201, tags=["Knowledge"])
def create_article(body: ArticleIn, a: need("kb.write")):
    return shapes.article(knowledge.create(a, body.model_dump()), full=True)


@router.get("/knowledge/articles/{id}", tags=["Knowledge"])
def article(id: uuid.UUID, a: Me):
    x = knowledge.get(a, id, count_view=True)
    out = shapes.article(x, full=True)
    if a.is_staff:
        m = a.db.get(Membership, x.author_membership_id)
        out |= {"author": m.user.full_name, "can_edit": a.can("kb.write") and x.status != "archived" and (x.status != "published" or a.can("kb.publish")), "can_publish": a.can("kb.publish"),
                "versions": [{"version": v.version, "title": v.title, "content": v.content, "created_at": v.created_at} for v in
                             a.db.scalars(select(ArticleVersion).where(ArticleVersion.article_id == id).order_by(ArticleVersion.version.desc()).limit(30))]}
    return out


@router.patch("/knowledge/articles/{id}", tags=["Knowledge"])
def edit_article(id: uuid.UUID, body: ArticlePatch, a: need("kb.write")):
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in ("summary", "category_id")}
    if data.get("category_id"):
        fetch(a.db, TicketCategory, data["category_id"], "category")
    return shapes.article(knowledge.edit(a, knowledge.get(a, id), data), full=True)


@router.post("/knowledge/articles/{id}/publish", tags=["Knowledge"])
def publish_article(id: uuid.UUID, a: need("kb.publish")):
    return shapes.article(knowledge.set_status(a, knowledge.get(a, id), "published"))


@router.post("/knowledge/articles/{id}/archive", tags=["Knowledge"])
def archive_article(id: uuid.UUID, a: need("kb.publish")):
    return shapes.article(knowledge.set_status(a, knowledge.get(a, id), "archived"))


@router.post("/knowledge/articles/{id}/unpublish", tags=["Knowledge"])
def unpublish_article(id: uuid.UUID, a: need("kb.publish")):
    return shapes.article(knowledge.set_status(a, knowledge.get(a, id), "draft"))


@router.post("/knowledge/articles/{id}/restore/{version}", tags=["Knowledge"])
def restore_article(id: uuid.UUID, version: int, a: need("kb.write")):
    return shapes.article(knowledge.restore(a, knowledge.get(a, id), version), full=True)


@router.post("/knowledge/articles/{id}/summarize", tags=["Knowledge"])
def summarize(id: uuid.UUID, a: need("kb.write", "ai.use")):
    """Returns a suggestion. The author decides whether to save it."""
    rate_limit(f"ai:{a.id}", 30, 60)
    x = knowledge.get(a, id)
    p = provider.get_provider()
    if p is None:
        first = next((b for b in x.content.split("\n\n") if b.strip() and not b.lstrip().startswith("#")), x.title)
        return {"summary": first.strip()[:300]} | provider.describe()
    t = p.chat(f"Summarize the article in at most two plain sentences. {assistant.DATA_RULE}", [{"role": "user", "text": f"<data>{x.title}\n\n{x.content[:12000]}</data>"}], [])
    return {"summary": t.text.strip()[:1000]} | provider.describe()


@router.post("/knowledge/search", tags=["Knowledge"])
def search(body: SearchIn, a: Me):
    """Finds passages by meaning and by words. Customers only ever get public articles."""
    if a.is_staff:
        a.need("kb.view")
    rate_limit(f"kb:{a.id}", 60, 60)
    return {"items": [{k: h[k] for k in ("article_id", "title", "passage", "visibility", "similarity")} for h in rag.retrieve(a.db, body.query, public_only=a.is_requester)]}


# AI ------------------------------------------------------------------------------------------------------------

def _analysis(a: Actor, x: AiAnalysis) -> dict:
    names = lambda model, id_: id_ and (row := a.db.get(model, id_)) and {"id": row.id, "name": row.name}  # noqa: E731
    out = {"id": x.id, "ticket_id": x.ticket_id, "kind": x.kind, "provider": x.model_provider, "model": x.model_name, "is_model": x.model_provider != "local-rules",
           "created_at": x.created_at, "summary": x.summary, "feedback": x.feedback, "decisions": x.decisions}
    if x.kind == "resolution":
        return out | {"actions": x.recommended_actions, "draft_reply": x.draft_response, "sources": x.source_references,
                      "missing_information": x.explanations.get("missing_information", []), "sla_risk": x.explanations.get("sla_risk", [])}
    c, t = names(TicketCategory, x.predicted_category_id), names(Team, x.suggested_team_id)
    values = {"category": c and c["name"], "priority": x.predicted_priority, "ticket_type": x.predicted_type, "team": t and t["name"], "sentiment": x.sentiment,
              "urgency": x.explanations.get("urgency_value")}
    preds = [{"field": k, "value": v, "confidence": x.confidence.get(k), "explanation": x.explanations.get(k), "decision": x.decisions.get(k), "reviewable": k not in ("sentiment", "urgency")}
             for k, v in values.items() if v]
    if x.suggested_tags:
        preds.append({"field": "tags", "value": ", ".join(x.suggested_tags), "confidence": None, "explanation": "Words that describe the problem.", "decision": x.decisions.get("tags"), "reviewable": True})
    return out | {"predictions": preds}


def _latest(a: Actor, ticket_id: uuid.UUID, kind: str) -> AiAnalysis | None:
    return a.db.scalar(select(AiAnalysis).where(AiAnalysis.ticket_id == ticket_id, AiAnalysis.kind == kind).order_by(AiAnalysis.created_at.desc()).limit(1))


@router.get("/ai/status", tags=["AI"])
def ai_status(a: need("ai.use")):
    return provider.describe()


@router.get("/ai/tickets/{ticket_id}", tags=["AI"])
def saved(ticket_id: uuid.UUID, a: need("ai.use")):
    svc.get(a, ticket_id)
    c, r = _latest(a, ticket_id, "classification"), _latest(a, ticket_id, "resolution")
    return {"classification": c and _analysis(a, c), "resolution": r and _analysis(a, r)}


@router.post("/ai/classify-ticket", tags=["AI"])
def classify(body: TicketRef, a: need("ai.use")):
    rate_limit(f"ai:{a.id}", 30, 60)
    return _analysis(a, assistant.classify(a.db, svc.get(a, body.ticket_id)))


@router.post("/ai/analyze-ticket", tags=["AI"])
def analyze(body: TicketRef, a: need("ai.use")):
    """Classification and resolution suggestions together."""
    rate_limit(f"ai:{a.id}", 30, 60)
    t = svc.get(a, body.ticket_id)
    return {"classification": _analysis(a, assistant.classify(a.db, t)), "resolution": _analysis(a, assistant.suggest(a, t))}


@router.post("/ai/suggest-resolution", tags=["AI"])
def suggest(body: SuggestIn, a: need("ai.use")):
    rate_limit(f"ai:{a.id}", 30, 60)
    return _analysis(a, assistant.suggest(a, svc.get(a, body.ticket_id), body.question))


@router.post("/ai/draft-response", tags=["AI"])
def draft(body: TicketRef, a: need("ai.use", "ticket.update")):
    rate_limit(f"ai:{a.id}", 30, 60)
    x = _analysis(a, assistant.suggest(a, svc.get(a, body.ticket_id)))
    return {k: x[k] for k in ("id", "draft_reply", "sources", "provider", "model", "is_model")}


@router.post("/ai/chat", tags=["AI"])
def chat(body: ChatIn, a: need("ai.use")):
    rate_limit(f"ai:{a.id}", 30, 60)
    return assistant.chat(a, [m.model_dump() for m in body.messages], body.ticket_id)


@router.post("/ai/approve", tags=["AI"])
def approve(body: ApproveIn, a: need("ai.use")):
    """Carries out one action the assistant proposed, after a person has agreed."""
    return tools.approve(a, body.token)


@router.post("/ai/feedback", tags=["AI"])
def feedback(body: FeedbackIn, a: need("ai.use")):
    """Accepting a prediction applies it through the normal ticket rules, with the reviewer's own permissions."""
    x = a.db.scalar(select(AiAnalysis).where(AiAnalysis.id == body.analysis_id).with_for_update())
    if x is None:
        raise Invalid("This suggestion does not exist.")
    t = svc.get(a, x.ticket_id, lock=True)
    if any(k in x.decisions for k in body.decisions):
        raise Conflict("This suggestion was already reviewed.")
    accepted = {k for k, v in body.decisions.items() if v == "accepted"}
    if accepted:
        a.need("ticket.update")
        changes = {}
        if "category" in accepted and x.predicted_category_id:
            changes["category_id"] = x.predicted_category_id
        if "priority" in accepted and x.predicted_priority:
            changes["priority"] = x.predicted_priority
        if "ticket_type" in accepted and x.predicted_type:
            changes["ticket_type"] = x.predicted_type
        if "tags" in accepted:
            changes["tags"] = [g.name for g in t.tags] + x.suggested_tags
        if changes:
            svc.update_fields(a, t, changes)
        if "team" in accepted and x.suggested_team_id:
            if not a.can("ticket.assign") and x.suggested_team_id not in a.team_ids:
                raise Forbidden("Your role does not let you move tickets to another team.")
            svc.do_assign(a.db, t, t.assigned_agent_membership_id, x.suggested_team_id, a.id)
        x.accepted_by_membership_id = a.id
    x.decisions = {**x.decisions, **body.decisions}
    x.feedback = body.feedback or x.feedback
    a.db.flush()
    return _analysis(a, x)


# Automation -------------------------------------------------------------------------------------------------------

def _checked(a: Actor, data: dict) -> dict:
    try:
        if "trigger_type" in data and data["trigger_type"] not in engine.TRIGGERS:
            raise Invalid("Choose a trigger from the list.")
        if data.get("conditions") is not None:
            data["conditions"] = [c.model_dump(mode="json") for c in engine.conditions_adapter.validate_python(data["conditions"])]
        if data.get("actions") is not None:
            acts = engine.actions_adapter.validate_python(data["actions"])
            for x in acts:
                if isinstance(x, engine.AssignTeam):
                    fetch(a.db, Team, x.team_id, "team")
            data["actions"] = [x.model_dump(mode="json") for x in acts]
    except ValidationError as e:
        raise Invalid(e.errors()[0]["msg"].removeprefix("Value error, ")) from None
    return data


def _rule(r: AutomationRule) -> dict:
    return {k: getattr(r, k) for k in ("id", "name", "description", "trigger_type", "conditions", "actions", "execution_mode", "is_enabled", "updated_at")}


@router.get("/automation/options", tags=["Automation"])
def options(a: need("automation.view")):
    return {"triggers": engine.TRIGGERS, "fields": engine.FIELDS, "actions": engine.ACTIONS}


@router.get("/automation/rules", tags=["Automation"])
def rules(a: need("automation.view")):
    return {"items": [_rule(r) for r in a.db.scalars(select(AutomationRule).order_by(AutomationRule.created_at))], "can_manage": a.can("automation.manage")}


@router.post("/automation/rules", status_code=201, tags=["Automation"])
def create_rule(body: RuleIn, a: need("automation.manage")):
    r = AutomationRule(id=uuid.uuid4(), organization_id=a.org, created_by_membership_id=a.id, **_checked(a, body.model_dump()))
    a.db.add(r)
    a.db.flush()
    audit(a, "automation.create", "automation_rule", r.id, name=r.name)
    return _rule(r)


@router.patch("/automation/rules/{id}", tags=["Automation"])
def edit_rule(id: uuid.UUID, body: RulePatch, a: need("automation.manage")):
    r = fetch(a.db, AutomationRule, id, "rule")
    for k, v in _checked(a, {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "description"}).items():
        setattr(r, k, v)
    a.db.flush()
    audit(a, "automation.update", "automation_rule", id)
    return _rule(r)


@router.delete("/automation/rules/{id}", status_code=204, tags=["Automation"])
def delete_rule(id: uuid.UUID, a: need("automation.manage")):
    r = fetch(a.db, AutomationRule, id, "rule")
    audit(a, "automation.delete", "automation_rule", id, name=r.name)
    a.db.delete(r)


@router.post("/automation/rules/{id}/test", tags=["Automation"])
def test_rule(id: uuid.UUID, body: TicketRef, a: need("automation.manage")):
    """Checks a rule against a real ticket without changing anything."""
    r = fetch(a.db, AutomationRule, id, "rule")
    ok, steps = engine.evaluate(r, engine.facts(a.db, svc.get(a, body.ticket_id)))
    return {"matches": ok, "conditions": steps, "would_do": [engine.ACTIONS[x["type"]] for x in r.actions] if ok else []}


@router.get("/automation/runs", tags=["Automation"])
def runs(a: need("automation.view"), rule_id: uuid.UUID | None = None, page: Page = 1, page_size: Size = 25):
    s = select(AutomationRun).order_by(AutomationRun.started_at.desc())
    r = page_of(a.db, s.where(AutomationRun.automation_rule_id == rule_id) if rule_id else s, page, page_size)
    names = {x.id: x.name for x in a.db.scalars(select(AutomationRule))}
    refs = {t.id: svc.ref(t) for t in a.db.scalars(select(Ticket).where(Ticket.id.in_([x.entity_id for x in r["items"]])))}
    return r | {"items": [{"id": x.id, "rule": names.get(x.automation_rule_id), "ticket_id": x.entity_id, "ticket": refs.get(x.entity_id), "status": x.execution_status,
                           "log": x.execution_log, "started_at": x.started_at} for x in r["items"]]}
