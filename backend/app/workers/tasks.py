"""Background jobs. Each one opens its own tenant session."""
import logging
import smtplib
import uuid
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy import delete, select

from app.automation.engine import escalate, run_trigger, run_unassigned
from app.core.config import settings
from app.core.security import now
from app.db.session import system_session, tenant_session
from app.models import OneTimeToken, Organization, RefreshToken, SlaClock, SlaPolicy, Ticket
from app.services import sla
from app.services import tickets as svc
from app.services.notifications import escalation_ids, notify
from app.workers.celery_app import celery

log = logging.getLogger("supportiq")


def _organizations() -> list[uuid.UUID]:
    with system_session() as db:
        return list(db.scalars(select(Organization.id).where(Organization.status == "active")))


def check_org_sla(org: uuid.UUID) -> dict:
    """Finds warnings, breaches and escalations. Each is recorded on the clock, so it happens once."""
    done = {"warned": 0, "breached": 0, "escalated": 0}
    with tenant_session(org) as db:
        ids = db.scalars(select(SlaClock.id).join(Ticket, Ticket.id == SlaClock.ticket_id).where(
            SlaClock.completed_at.is_(None), SlaClock.paused_at.is_(None), Ticket.archived_at.is_(None))
            .order_by(SlaClock.due_at)).all()
        for clock_id in ids:
            # Skip rows another worker is handling right now.
            c = db.scalar(select(SlaClock).where(SlaClock.id == clock_id, SlaClock.completed_at.is_(None),
                                                 SlaClock.paused_at.is_(None)).with_for_update(skip_locked=True))
            if c is None:
                continue
            t, at = db.get(Ticket, c.ticket_id), now()
            v = sla.view(db, c, at)
            who = {t.assigned_agent_membership_id} | escalation_ids(db, t.assigned_team_id)
            what = "First response" if c.metric_type == "response" else "Resolution"
            if v["state"] == "breached" and c.breached_at is None:
                c.breached_at = c.due_at
                svc.record(db, t, None, "sla_breached", new={"metric": c.metric_type})
                notify(db, org, who, "sla_breach", f"{svc.ref(t)} missed its SLA", f"{what} was due. {t.subject}", ("ticket", t.id))
                run_trigger(db, "sla.breached", t, f"breach:{c.id}")
                done["breached"] += 1
            elif v["state"] == "at_risk" and c.warned_at is None:
                c.warned_at = at
                minutes = max(1, v["remaining_seconds"] // 60)
                notify(db, org, who, "sla_warning", f"{svc.ref(t)} is close to its SLA deadline",
                       f"{what} is due in {minutes} minutes. {t.subject}", ("ticket", t.id))
                run_trigger(db, "sla.at_risk", t, f"risk:{c.id}")
                done["warned"] += 1
            if c.escalated_at is None:
                used = 100 * (1 - v["remaining_seconds"] / c.target_seconds)
                for r in db.get(SlaPolicy, c.sla_policy_id).escalation_rules:
                    if r["metric"] == c.metric_type and used >= r["at_percent"]:
                        c.escalated_at = at
                        escalate(db, t, f"{what} time is {int(used)}% used")
                        done["escalated"] += 1
                        break
            db.commit()
    return done


@celery.task
def check_sla() -> None:
    for org in _organizations():
        try:
            log.info("sla check", extra={"org": str(org), **check_org_sla(org)})
        except Exception:
            log.exception("sla check failed", extra={"org": str(org)})


@celery.task
def check_unassigned() -> None:
    for org in _organizations():
        with tenant_session(org) as db:
            run_unassigned(db)
            db.commit()


@celery.task(autoretry_for=(Exception,), retry_backoff=True, max_retries=2)
def classify_ticket(org: str, ticket_id: str) -> None:
    from app.ai.assistant import classify
    with tenant_session(uuid.UUID(org)) as db:
        t = db.get(Ticket, uuid.UUID(ticket_id))
        if t:
            classify(db, t)
            db.commit()


@celery.task(autoretry_for=(Exception,), retry_backoff=True, max_retries=2)
def index_article(org: str, article_id: str) -> None:
    from app.ai.rag import index
    from app.models import Article
    with tenant_session(uuid.UUID(org)) as db:
        a = db.get(Article, uuid.UUID(article_id))
        if a:
            index(db, a)
            db.commit()


@celery.task(autoretry_for=(smtplib.SMTPException, OSError), retry_backoff=True, max_retries=4)
def send_email(to: str, subject: str, text: str) -> None:
    if not settings.SMTP_HOST:
        log.info("email skipped: SMTP_HOST is not set", extra={"subject": subject})
        return
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = settings.SMTP_FROM, to, subject.replace("\n", " ")
    m.set_content(f"{text}\n\nOpen SupportIQ: {settings.FRONTEND_URL}")
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as s:
        if settings.SMTP_USERNAME:
            s.starttls()
            s.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        s.send_message(m)


@celery.task
def clean_up() -> None:
    with system_session() as db:
        db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now() - timedelta(days=1)))
        db.execute(delete(OneTimeToken).where(OneTimeToken.expires_at < now() - timedelta(days=1)))
        db.commit()
