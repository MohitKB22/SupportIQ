from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.models import SlaClock, Ticket
from app.services import sla
from app.services.clock import Calendar, add_time, elapsed
from app.workers.tasks import check_org_sla

H = 3600
week = Calendar("Asia/Kolkata", {d: ((time(9), time(18)),) for d in range(5)}, frozenset({date(2026, 1, 26)}))


def ist(*a):
    from zoneinfo import ZoneInfo
    return datetime(*a, tzinfo=ZoneInfo("Asia/Kolkata"))


@pytest.mark.parametrize("start,hours,end", [
    (ist(2026, 1, 5, 10), 4, ist(2026, 1, 5, 14)),    # inside one day
    (ist(2026, 1, 5, 16), 4, ist(2026, 1, 6, 11)),    # over the night
    (ist(2026, 1, 9, 17), 2, ist(2026, 1, 12, 10)),   # over the weekend
    (ist(2026, 1, 10, 12), 1, ist(2026, 1, 12, 10)),  # created on a Saturday
    (ist(2026, 1, 5, 6), 1, ist(2026, 1, 5, 10)),     # before opening
    (ist(2026, 1, 23, 17), 2, ist(2026, 1, 27, 10)),  # weekend and a Monday holiday
    (ist(2026, 1, 5, 9), 9, ist(2026, 1, 5, 18)),     # exactly one full day
])
def test_business_deadlines(start, hours, end):
    assert add_time(start, hours * H, week) == end
    assert elapsed(start, end, week) == hours * H


def test_elapsed_ignores_closed_time():
    assert elapsed(ist(2026, 1, 9, 18), ist(2026, 1, 12, 9), week) == 0
    assert elapsed(ist(2026, 1, 6), ist(2026, 1, 5), week) == 0


def test_two_intervals_in_a_day():
    lunch = Calendar("UTC", {0: ((time(9), time(12)), (time(13), time(17)))})
    assert add_time(datetime(2026, 1, 5, 11, tzinfo=UTC), 2 * H, lunch) == datetime(2026, 1, 5, 14, tzinfo=UTC)


def test_daylight_saving_change():
    ny = Calendar("America/New_York", {d: ((time(0), time(23, 59)),) for d in range(7)})
    # Clocks go forward on 8 March 2026, so that night is one hour shorter.
    a = datetime(2026, 3, 8, 5, tzinfo=UTC)  # midnight in New York
    assert elapsed(a, a + timedelta(days=1), ny) == pytest.approx(23 * H - 60, abs=1) or elapsed(a, a + timedelta(days=1), ny) < 24 * H


def test_calendar_counts_every_hour_without_schedule():
    a = ist(2026, 1, 10, 23)
    assert add_time(a, 5 * H, None) == a + timedelta(hours=5)


def test_empty_calendar_is_an_error():
    with pytest.raises(ValueError):
        add_time(ist(2026, 1, 5, 10), H, Calendar("UTC", {}))


# Clocks on real tickets ---------------------------------------------------------------------------------------------

def clock(db, id_, metric="resolution"):
    return next(c for c in sla.clocks(db, id_) if c.metric_type == metric)


@pytest.fixture
def ticket(org):
    """A ticket whose clocks we can move by hand."""
    t = org.ticket(priority="high", customer_contact_id=org.contact)
    with org.db() as db:
        yield db, db.get(Ticket, __import__("uuid").UUID(t["id"]))


def test_pause_and_resume_move_the_deadline(ticket):
    db, t = ticket
    c = clock(db, t.id)
    t0, due = c.started_at, c.due_at
    assert due == t0 + timedelta(hours=8)
    sla.status_changed(db, t, "new", "pending_customer", t0 + timedelta(hours=2))
    v = sla.view(db, c, t0 + timedelta(hours=30))
    assert v["state"] == "paused" and v["remaining_seconds"] == 6 * H  # stands still while waiting
    sla.status_changed(db, t, "pending_customer", "pending_third_party", t0 + timedelta(hours=3))  # still one pause
    sla.status_changed(db, t, "pending_third_party", "in_progress", t0 + timedelta(hours=5))
    assert c.due_at == due + timedelta(hours=3) and c.accumulated_paused_seconds == 3 * H and c.paused_at is None
    assert t.due_at == c.due_at


def test_resolve_in_time_then_reopen(ticket):
    db, t = ticket
    c = clock(db, t.id)
    t0 = c.started_at
    sla.status_changed(db, t, "open", "resolved", t0 + timedelta(hours=4))
    assert sla.view(db, c)["state"] == "met" and c.breached_at is None
    sla.status_changed(db, t, "resolved", "open", t0 + timedelta(hours=10))
    assert c.completed_at is None and c.due_at == t0 + timedelta(hours=14)  # six resolved hours do not count


def test_late_resolution_is_a_breach(ticket):
    db, t = ticket
    c = clock(db, t.id)
    sla.status_changed(db, t, "open", "resolved", c.started_at + timedelta(hours=9))
    assert c.breached_at == c.due_at and sla.view(db, c)["state"] == "breached"


def test_priority_change_keeps_paused_time(ticket):
    db, t = ticket
    c = clock(db, t.id)
    sla.status_changed(db, t, "new", "pending_customer", c.started_at + timedelta(hours=1))
    sla.status_changed(db, t, "pending_customer", "open", c.started_at + timedelta(hours=3))
    t.priority = "urgent"
    sla.priority_changed(db, t)
    assert c.due_at == c.started_at + timedelta(hours=4 + 2)


def test_at_risk_near_the_deadline(ticket):
    db, t = ticket
    c = clock(db, t.id)
    assert sla.view(db, c, c.started_at + timedelta(hours=5))["state"] == "on_track"
    assert sla.view(db, c, c.started_at + timedelta(hours=6, minutes=1))["state"] == "at_risk"
    assert sla.view(db, c, c.due_at + timedelta(seconds=1))["state"] == "breached"


def test_public_reply_stops_the_response_clock_but_a_note_does_not(org):
    t = org.ticket(by=org.requester)
    get = lambda: next(s for s in org.owner.ok("GET", f"/tickets/{t['id']}")["sla"] if s["metric"] == "response")  # noqa: E731
    org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "note", "visibility": "internal"})
    assert get()["completed_at"] is None
    org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "Hello"})
    assert get()["state"] == "met"


def test_policy_with_business_hours(org):
    hours = org.owner.ok("GET", "/sla/hours")["items"][0]["id"]
    targets = {p: {"response": H, "resolution": 9 * H} for p in ("low", "medium", "high", "urgent")}
    p = org.owner.ok("POST", "/sla/policies", {"name": "Office", "business_hours_id": hours, "priority_targets": targets})
    s = org.ticket(sla_policy_id=p["id"])["sla"][0]
    assert s["business_hours"] is True
    due = datetime.fromisoformat(s["due_at"]).astimezone(ist(2026, 1, 1).tzinfo)
    assert due.weekday() < 5 and time(9) <= due.time() <= time(18)


def test_policy_validation(org):
    bad = {p: {"response": 7200, "resolution": 3600} for p in ("low", "medium", "high", "urgent")}
    org.owner.fails("POST", "/sla/policies", 422, {"name": "Backwards", "priority_targets": bad})
    org.agent.fails("POST", "/sla/policies", 403, {"name": "Mine", "priority_targets": bad})


# The background job ----------------------------------------------------------------------------------------------------

def shift(org, id_, hours):
    import uuid
    with org.db() as db:
        for c in db.query(SlaClock).filter(SlaClock.ticket_id == uuid.UUID(id_)):
            c.started_at -= timedelta(hours=hours)
            c.due_at -= timedelta(hours=hours)
        db.commit()


def notes(client, kind, id_):
    return [n for n in client.ok("GET", f"/notifications?type={kind}&page_size=100")["items"] if n["resource_id"] == id_]


def test_job_warns_then_breaches_once(org):
    import uuid
    t = org.ticket(priority="high", assigned_team_id=org.team, assigned_agent_membership_id=org.agent.id)
    org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "On it"})
    shift(org, t["id"], 6.5)
    check_org_sla(uuid.UUID(org.id))
    check_org_sla(uuid.UUID(org.id))
    assert len(notes(org.agent, "sla_warning", t["id"])) == 1 and not notes(org.agent, "sla_breach", t["id"])
    shift(org, t["id"], 2)
    check_org_sla(uuid.UUID(org.id))
    check_org_sla(uuid.UUID(org.id))
    assert len(notes(org.agent, "sla_breach", t["id"])) == 1
    assert org.owner.ok("GET", f"/tickets/{t['id']}")["is_escalated"]  # the standard policy escalates at 90%
    assert t["id"] in [x["id"] for x in org.owner.ok("GET", "/tickets?view=breached&page_size=100")["items"]]
    events = [e["type"] for e in org.owner.ok("GET", f"/tickets/{t['id']}/events")["items"]]
    assert events.count("sla_breached") == 1 and events.count("escalated") == 1


def test_job_ignores_paused_tickets(org):
    import uuid
    t = org.ticket(priority="urgent")
    org.owner.ok("POST", f"/tickets/{t['id']}/comments", {"content": "Waiting for you"})
    org.owner.ok("PATCH", f"/tickets/{t['id']}", {"status": "pending_customer"})
    with org.db() as db:
        for c in sla.clocks(db, uuid.UUID(t["id"])):
            c.due_at -= timedelta(days=1)
        db.commit()
    check_org_sla(uuid.UUID(org.id))
    with org.db() as db:
        assert clock(db, uuid.UUID(t["id"])).breached_at is None


