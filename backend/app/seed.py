"""Fills an empty development database with connected demo data.

    python -m app.seed            # refuses to run in production or on a database with data
"""
import random
import secrets
import sys
import uuid
from datetime import datetime, time, timedelta

from sqlalchemy import select, text

from app import seed_data as D
from app.ai.assistant import classify
from app.ai.rag import index
from app.core.config import settings
from app.core.security import hash_password, now
from app.db.session import system_session, tenant_session
from app.models import (
    Article, ArticleVersion, AutomationRule, BusinessHoliday, BusinessHourInterval, BusinessHours, CsatSurvey, Customer, CustomerContact, Incident,
    IncidentTicket, IncidentUpdate, Membership, Notification, Organization, SlaPolicy, Team, TeamMembership, Ticket, TicketCategory, TicketComment, TicketEvent, User,
)
from app.services import sla
from app.services.common import slugify
from app.services.setup import create_organization
from app.services.tickets import set_tags

PASSWORD = "Demo-pass-2026"  # noqa: S105 development only
STAFF = {
    "Meridian Systems": [("Priya Nair", "owner"), ("Rohan Deshmukh", "admin"), ("Ayesha Khan", "manager"), ("Sneha Iyer", "agent"), ("Daniel D'Souza", "agent"), ("Arvind Kumar", "agent")],
    "Kaveri Retail Group": [("Leela Krishnan", "owner"), ("Farhan Ansari", "admin"), ("Tara Bhatt", "agent"), ("Vivek Rane", "agent")],
}
TEAMS = {"Meridian Systems": {"Technical Support": ["Hardware", "Software", "Email", "Billing"], "Infrastructure": ["Security", "Access"], "Network Support": ["Network"]},
         "Kaveri Retail Group": {"Store IT": ["Hardware", "Software", "Email", "Billing", "Security", "Access", "Network"]}}
REPLIES = ["Thank you for reporting this. I am looking into it now.", "Hello, I have picked this up and will update you shortly.", "Thanks for the details. I am checking the logs."]
THANKS = ["That fixed it, thank you.", "It works again. Thanks for the quick help.", "Confirmed, all good now."]
MORE = ["It happened again this morning.", "I tried restarting and nothing changed.", "Two colleagues have the same problem."]
REVIEWS = {5: ["Quick and friendly.", "Solved in minutes."], 4: ["Good help, thank you."], 3: ["Took longer than I hoped."], 2: ["I had to explain the problem twice."]}


def email(name: str, domain: str) -> str:
    return f"{slugify(name.replace(chr(39), '')).replace('-', '.')}@{domain}"


def main() -> None:
    if settings.APP_ENV == "production":
        sys.exit("Demo data is not allowed in production.")
    rnd = random.Random(7)  # noqa: S311
    # A public demo gets a password nobody knows. People enter it by picking a role.
    hashed = hash_password(secrets.token_urlsafe(24) if settings.APP_ENV == "demo" else PASSWORD)
    with system_session() as db:
        if db.scalar(select(Organization.id).limit(1)):
            sys.exit("The database already has data. Nothing was changed.")
        db.add(User(full_name="Platform Admin", email="platform@supportiq.demo", password_hash=hashed, is_platform_admin=True))
        orgs = {}
        for name, people in STAFF.items():
            domain = "meridian.demo" if name.startswith("Meridian") else "kaveri.demo"
            users = []
            for full, role in people:
                u = User(id=uuid.uuid4(), full_name=full, email=email(full, domain), password_hash=hashed, email_verified_at=now())
                db.add(u)
                users.append((u, role))
            db.flush()
            o = create_organization(db, name, "Asia/Kolkata", users[0][0], "IT services" if domain[0] == "m" else "Retail", defaults=False)
            o.settings = {**o.settings, "plan": "growth", "currency": "INR", "cost_per_hour": 900}
            for u, role in users[1:]:
                db.add(Membership(id=uuid.uuid4(), organization_id=o.id, user_id=u.id, role=role, membership_status="active", preferences={}))
            orgs[name] = o.id
        db.commit()
    people = iter(D.PEOPLE)
    for name, org in orgs.items():
        main_org = name.startswith("Meridian")
        with system_session() as db:  # portal accounts for the first contact of each customer
            customers = D.CUSTOMERS[:7] if main_org else D.CUSTOMERS[7:]
            contacts = []
            for company, industry in customers:
                for i in range(3):
                    n = next(people)
                    contacts.append((company, industry, n, email(n, slugify(company).replace("-", "") + ".demo"), i))
            for _, _, n, mail, i in contacts:
                if i == 0:
                    u = User(id=uuid.uuid4(), full_name=n, email=mail, password_hash=hashed, email_verified_at=now())
                    db.add(u)
                    db.flush()
                    db.add(Membership(id=uuid.uuid4(), organization_id=org, user_id=u.id, role="requester", membership_status="active", preferences={}))
            db.commit()
        with tenant_session(org) as db:
            fill(db, org, main_org, contacts, rnd)
            db.commit()
    print(f"Done. Sign in with any demo account and the password {PASSWORD}")
    print("  Owner:    priya.nair@meridian.demo      Manager:  ayesha.khan@meridian.demo")
    print("  Agent:    sneha.iyer@meridian.demo      Customer: meera.kulkarni@sahyadrilogistics.demo")
    print("  Other organization: leela.krishnan@kaveri.demo      Platform: platform@supportiq.demo")


def fill(db, org, main_org, contacts, rnd) -> None:
    members = {m.user.full_name: m for m in db.scalars(select(Membership))}
    by_email = {m.user.email: m for m in members.values()}
    staff = [m for m in members.values() if m.role != "requester"]
    agents = [m for m in staff if m.role in ("agent", "manager")]
    owner = next(m for m in staff if m.role == "owner")
    lead = next((m for m in staff if m.role == "manager"), owner)
    teams, cats = {}, {}
    for i, (t, cs) in enumerate(TEAMS["Meridian Systems" if main_org else "Kaveri Retail Group"].items()):
        team = Team(id=uuid.uuid4(), organization_id=org, name=t, description=f"Handles {', '.join(c.lower() for c in cs)}", team_lead_membership_id=lead.id if i == 0 else agents[i % len(agents)].id, is_active=True)
        db.add(team)
        db.flush()
        team_people = {lead.id, agents[i % len(agents)].id, agents[(i + 1) % len(agents)].id}
        db.add_all(TeamMembership(organization_id=org, team_id=team.id, membership_id=m) for m in team_people)
        teams[t] = (team, [m for m in agents if m.id in team_people])
        for c in cs:
            cats[c] = TicketCategory(id=uuid.uuid4(), organization_id=org, name=c, default_team_id=team.id, is_active=True)
            db.add(cats[c])
    db.flush()
    team_for = {c: next(v for v in teams.values() if v[0].id == cat.default_team_id) for c, cat in cats.items()}
    policies = [db.scalar(select(SlaPolicy))]
    weekdays = db.scalar(select(BusinessHours))
    policies.append(SlaPolicy(id=uuid.uuid4(), organization_id=org, name="Business hours", description="Counts working hours only", business_hours_id=weekdays.id, priority_targets=sla.DEFAULT_TARGETS,
                              pause_statuses=sla.DEFAULT_PAUSE, escalation_rules=[{"metric": "resolution", "at_percent": 80}], is_active=True, is_default=False))
    if main_org:
        ext = BusinessHours(id=uuid.uuid4(), organization_id=org, name="Six days, long hours", timezone="Asia/Kolkata")
        db.add(ext)
        db.flush()
        db.add_all(BusinessHourInterval(organization_id=org, business_hours_id=ext.id, weekday=d, start_time=time(8), end_time=time(22)) for d in range(6))
        fast = {k: {"response": max(600, v["response"] // 2), "resolution": v["resolution"] // 2} for k, v in sla.DEFAULT_TARGETS.items()}
        policies.append(SlaPolicy(id=uuid.uuid4(), organization_id=org, name="Premium customers", description="Half the standard times, every hour counts", priority_targets=fast, pause_statuses=sla.DEFAULT_PAUSE,
                                  escalation_rules=[{"metric": "response", "at_percent": 80}, {"metric": "resolution", "at_percent": 80}], is_active=True, is_default=False))
    db.add_all(policies[1:])
    year = now().year
    db.add_all(BusinessHoliday(organization_id=org, name=n, holiday_date=datetime(y, m, d).date()) for y in (year, year + 1) for n, m, d in [("Republic Day", 1, 26), ("Independence Day", 8, 15), ("Gandhi Jayanti", 10, 2)])
    db.flush()
    who = []
    made = {}
    for company, industry, n, mail, i in contacts:
        if company not in made:
            made[company] = Customer(id=uuid.uuid4(), organization_id=org, company_name=company, industry=industry, account_status="at_risk" if len(made) == 3 else "active",
                                     account_manager_membership_id=rnd.choice(staff).id, phone=f"+91 20 5550 {1000 + len(who):04d}", website=f"https://{mail.split('@')[1]}", created_at=now() - timedelta(days=rnd.randint(200, 700)))
            db.add(made[company])
            db.flush()
        c = CustomerContact(id=uuid.uuid4(), organization_id=org, customer_id=made[company].id, membership_id=by_email[mail].id if mail in by_email else None, name=n, email=mail, phone=f"+91 98 5550 {2000 + len(who):04d}",
                            designation=["Office manager", "Finance lead", "Operations"][i], is_primary=i == 0)
        db.add(c)
        who.append(c)
    db.flush()
    arts = []
    for title, cat, vis, tags, body in D.ARTICLES if main_org else D.ARTICLES[:0]:
        at = now() - timedelta(days=rnd.randint(60, 300))
        a = Article(id=uuid.uuid4(), organization_id=org, title=title, slug=slugify(title), summary=body.split("\n\n")[0] if not body.startswith("#") else None, content=body, category_id=cats[cat].id, tags=tags,
                    author_membership_id=rnd.choice(agents).id, visibility=vis, status="published", current_version=1, view_count=rnd.randint(8, 240), published_at=at, created_at=at)
        db.add(a)
        db.flush()
        db.add(ArticleVersion(organization_id=org, article_id=a.id, version=1, title=title, content=body, editor_membership_id=a.author_membership_id, created_at=at))
        index(db, a)
        arts.append(a)
    rows = tickets(db, org, 70 if main_org else 30, who, cats, team_for, policies, rnd)
    incidents(db, org, D.INCIDENTS[:7] if main_org else D.INCIDENTS[7:], rows, agents, team_for, rnd)
    rules(db, org, owner, teams, main_org)
    latest = sorted(rows, key=lambda t: t.created_at)[-8:]
    for m in staff:
        for i, t in enumerate(rnd.sample(latest, 3)):
            db.add(Notification(organization_id=org, recipient_membership_id=m.id, notification_type=["ticket_assigned", "customer_reply", "sla_warning"][i], title=[f"SIQ-{t.ticket_number} is assigned to you", f"New reply on SIQ-{t.ticket_number}", f"SIQ-{t.ticket_number} is close to its SLA deadline"][i],
                                message=t.subject, resource_type="ticket", resource_id=t.id, is_read=i == 1, created_at=t.created_at + timedelta(minutes=5)))
    for t in latest:
        if t.status not in ("resolved", "closed"):
            classify(db, t)


def tickets(db, org, count, who, cats, team_for, policies, rnd) -> list:
    out = []
    # Older tickets are finished. The newest dozen or so are still open, with a few running late.
    ages = sorted((rnd.uniform(3, 75) for _ in range(count - count // 4)), reverse=True) + sorted((rnd.uniform(0.02, 2.4) for _ in range(count // 4)), reverse=True)
    for n, age in enumerate(ages):
        subject, desc, cat, typ, pr, fix = D.TICKETS[n % len(D.TICKETS)] if n % 3 else rnd.choice(D.TICKETS)
        c, site = rnd.choice(who[:3] if n % 9 == 0 else who), rnd.choice(D.SITES)
        at = now() - timedelta(days=age)
        team, members = team_for[cat]
        finished = age > 3
        agent = rnd.choice(members) if finished or rnd.random() < 0.7 else None
        policy = policies[2] if len(policies) > 2 and n % 5 == 0 else policies[1] if n % 4 == 1 else policies[0]
        t = Ticket(id=uuid.uuid4(), organization_id=org, ticket_number=1001 + n, subject=f"{subject}, {site}", description=f"{desc}\n\nLocation: {site}", ticket_type=typ, priority=pr, status="new", source=rnd.choice(["portal", "portal", "email", "chat"]),
                   requester_membership_id=c.membership_id, customer_id=c.customer_id, customer_contact_id=c.id, created_by_membership_id=c.membership_id or members[0].id, assigned_team_id=team.id, assigned_agent_membership_id=agent.id if agent else None,
                   category_id=cats[cat].id, sla_policy_id=policy.id, custom_fields={}, created_at=at, updated_at=at, is_escalated=False)
        db.add(t)
        db.flush()
        set_tags(db, t, [cat, subject.split()[0]] if len(subject.split()[0]) > 3 else [cat])
        sla.start(db, t)
        event(db, t, c.membership_id, "created", at, new={"status": "new", "priority": pr})
        target = policy.priority_targets[pr]
        if agent:
            t.status = "open"
            event(db, t, members[0].id, "assigned", at + timedelta(minutes=3), {"agent": None}, {"agent": str(agent.id), "team": str(team.id)})
            wait = target["response"] * (rnd.uniform(1.1, 1.6) if rnd.random() < 0.1 else rnd.uniform(0.1, 0.85))
            first = at + timedelta(seconds=wait)
            if first < now():
                say(db, t, agent.id, rnd.choice(REPLIES), first)
                t.first_responded_at = first
                sla.responded(db, t, first)
                t.status = "in_progress"
        if finished:
            took = target["resolution"] * (rnd.uniform(1.05, 1.7) if rnd.random() < 0.12 else rnd.uniform(0.25, 0.9))
            end = min(at + timedelta(seconds=max(took, 1800)), now() - timedelta(hours=1))
            end = max(end, t.first_responded_at + timedelta(minutes=5))
            if rnd.random() < 0.4 and c.membership_id:
                say(db, t, c.membership_id, rnd.choice(MORE), t.first_responded_at + (end - t.first_responded_at) * 0.4)
            say(db, t, agent.id, fix, end - timedelta(minutes=2))
            old, t.status = t.status, "resolved"
            t.resolved_at = end
            t.custom_fields = {"handling_minutes": rnd.choice([15, 20, 30, 45, 60, 90])}
            sla.status_changed(db, t, old, "resolved", end)
            event(db, t, agent.id, "resolved", end, {"status": old}, {"status": "resolved"}, note=fix)
            if c.membership_id:
                say(db, t, c.membership_id, rnd.choice(THANKS), end + timedelta(minutes=20))
            if rnd.random() < 0.7:
                r = rnd.choices([5, 4, 3, 2], [55, 28, 12, 5])[0]
                db.add(CsatSurvey(organization_id=org, ticket_id=t.id, customer_contact_id=c.id, rating=r, feedback=rnd.choice([*REVIEWS[r], None]), submitted_at=end + timedelta(hours=2)))
            if age > 14:
                t.status, t.closed_at = "closed", end + timedelta(days=3)
                event(db, t, None, "closed", t.closed_at, {"status": "resolved"}, {"status": "closed"})
            t.updated_at = t.closed_at or end
        elif agent and rnd.random() < 0.3 and t.status == "in_progress":
            pause = t.first_responded_at + (now() - t.first_responded_at) * 0.5
            t.status = "pending_customer"
            say(db, t, agent.id, "Could you send a screenshot of the error?", pause)
            say(db, t, agent.id, "Same pattern as last month. Waiting for the screenshot before I escalate.", pause + timedelta(minutes=1), "internal")
            sla.status_changed(db, t, "in_progress", "pending_customer", pause)
            event(db, t, agent.id, "status_changed", pause, {"status": "in_progress"}, {"status": "pending_customer"})
        db.flush()
        out.append(t)
    db.execute(text("UPDATE organizations SET next_ticket_number = :n WHERE id = :o"), {"n": 1001 + count, "o": org})
    return out


def say(db, t, author, words, at, visibility="public") -> None:
    db.add(TicketComment(organization_id=t.organization_id, ticket_id=t.id, author_membership_id=author, content=words, visibility=visibility, created_at=at))
    event(db, t, author, "comment_added", at, new={"visibility": visibility})


def event(db, t, actor, kind, at, old=None, new=None, **meta) -> None:
    db.add(TicketEvent(organization_id=t.organization_id, ticket_id=t.id, actor_membership_id=actor, event_type=kind, old_value=old, new_value=new, event_metadata=meta, created_at=at))


def incidents(db, org, items, rows, agents, team_for, rnd) -> None:
    for n, (title, desc, sev, cat, cause, fix) in enumerate(items):
        done = bool(fix)
        at = now() - (timedelta(days=rnd.uniform(5, 60)) if done else timedelta(hours=rnd.uniform(1, 9)))
        end = at + timedelta(hours=rnd.uniform(1, 7)) if done else None
        i = Incident(id=uuid.uuid4(), organization_id=org, incident_number=101 + n, title=title, description=desc, severity=sev, status="closed" if done and n % 2 == 0 else "resolved" if done else "investigating",
                     owner_membership_id=rnd.choice(agents).id, team_id=team_for[cat][0].id, root_cause=cause or None, resolution_notes=fix or None, detected_at=at, resolved_at=end, created_at=at, is_escalated=not done and n % 2 == 1)
        db.add(i)
        db.flush()
        log = [("created", f"Incident opened as {sev.upper().replace('SEV', 'SEV-')}", at), ("status", "Status changed from detected to investigating", at + timedelta(minutes=6)), ("note", "Affected customers were told. Next update in 30 minutes.", at + timedelta(minutes=15))]
        if done:
            log += [("status", "Status changed from investigating to identified", at + (end - at) * 0.5), ("root_cause", "Root cause recorded", at + (end - at) * 0.6), ("status", "Status changed from identified to resolved", end)]
        db.add_all(IncidentUpdate(organization_id=org, incident_id=i.id, actor_membership_id=i.owner_membership_id, kind=k, message=m, created_at=w) for k, m, w in log)
        close = sorted((t for t in rows if t.assigned_team_id == i.team_id), key=lambda t: abs((t.created_at - at).total_seconds()))[:3]
        db.add_all(IncidentTicket(organization_id=org, incident_id=i.id, ticket_id=t.id) for t in close)


def rules(db, org, owner, teams, main_org) -> None:
    def add(name, desc, trigger, conds, acts, enabled=True):
        db.add(AutomationRule(organization_id=org, name=name, description=desc, trigger_type=trigger, conditions=conds, actions=acts, execution_mode="live", is_enabled=enabled, created_by_membership_id=owner.id))
    is_ = lambda f, v: {"field": f, "op": "is", "value": v}  # noqa: E731
    boss = "manager" if main_org else "admin"
    add("Alert managers to urgent tickets", "Sends an alert as soon as an urgent ticket arrives", "ticket.created", [is_("priority", "urgent")], [{"type": "notify_role", "role": boss}])
    add("Escalate before the SLA deadline", "Tells the team leader while there is still time", "sla.at_risk", [], [{"type": "escalate"}])
    add("Reopen when the customer replies", "Only within the reopen period in Settings", "ticket.customer_replied", [is_("status", "resolved")], [{"type": "reopen"}])
    add("Ask for feedback", "Sends a rating request when a ticket is resolved", "ticket.resolved", [], [{"type": "send_csat"}])
    add("Alert when nobody picks up a ticket", "After 15 minutes without an agent", "ticket.unassigned", [{"field": "minutes_open", "op": "at_least", "value": 15}], [{"type": "notify_role", "role": boss}])
    if main_org:
        add("Send network tickets to Network Support", "Based on the category", "ticket.created", [is_("category", "Network")], [{"type": "assign_team", "team_id": str(teams["Network Support"][0].id)}])
        add("Tag phishing reports", "Makes them easy to find", "ticket.created", [{"field": "subject", "op": "contains", "value": "suspicious"}], [{"type": "add_tag", "tag": "phishing"}, {"type": "set_priority", "priority": "high"}])
        add("Alert when the priority becomes urgent", "For tickets that get worse", "ticket.priority_changed", [is_("priority", "urgent")], [{"type": "notify_team_lead"}])
        add("Tell managers about missed deadlines", "For every missed SLA", "sla.breached", [], [{"type": "notify_role", "role": "manager"}])
        add("Tag portal requests", "Turned off by default", "ticket.created", [is_("source", "portal")], [{"type": "add_tag", "tag": "portal"}], False)


if __name__ == "__main__":
    main()
