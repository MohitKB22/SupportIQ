"""Reports. Everything is counted in SQL from live rows; nothing is cached or stored as a total."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass
class Range:
    start: datetime
    end: datetime
    team: UUID | None = None
    tz: str = "UTC"

    @property
    def params(self) -> dict:
        return {"a": self.start, "b": self.end, "team": self.team, "tz": self.tz}


T = "archived_at IS NULL AND (CAST(:team AS uuid) IS NULL OR assigned_team_id = :team)"
TT = "t.archived_at IS NULL AND (CAST(:team AS uuid) IS NULL OR t.assigned_team_id = :team)"
OPEN = "status NOT IN ('resolved','closed')"


def rows(db: Session, sql: str, r: Range, **kw) -> list[dict]:
    return [dict(x) for x in db.execute(text(sql), r.params | kw).mappings()]


def one(db: Session, sql: str, r: Range) -> dict:
    return rows(db, sql, r)[0]


def f(v) -> float | None:
    return None if v is None else round(float(v), 2)


def pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def kpis(db: Session, r: Range) -> dict:
    """Counts of open work are for this moment. Created, resolved, breaches and averages are for the period."""
    k = one(db, f"""SELECT count(*) FILTER (WHERE created_at >= :a AND created_at < :b) AS total,
        count(*) FILTER (WHERE {OPEN}) AS open, count(*) FILTER (WHERE {OPEN} AND assigned_agent_membership_id IS NULL) AS unassigned,
        count(*) FILTER (WHERE status = 'in_progress') AS in_progress,
        count(*) FILTER (WHERE resolved_at >= :a AND resolved_at < :b) AS resolved,
        avg(extract(epoch FROM resolved_at - created_at)) FILTER (WHERE resolved_at >= :a AND resolved_at < :b) AS avg_resolution_seconds,
        avg(extract(epoch FROM first_responded_at - created_at)) FILTER (WHERE first_responded_at >= :a AND first_responded_at < :b) AS avg_response_seconds
        FROM tickets WHERE {T}""", r)
    k["critical_incidents"] = one(db, "SELECT count(*) AS n FROM incidents WHERE severity = 'sev1' AND status NOT IN ('resolved','closed') AND (CAST(:team AS uuid) IS NULL OR team_id = :team)", r)["n"]
    k["sla_breaches"] = one(db, f"SELECT count(*) AS n FROM ticket_sla_clocks c JOIN tickets t ON t.id = c.ticket_id WHERE c.breached_at >= :a AND c.breached_at < :b AND {TT}", r)["n"]
    # The same tickets as the "Missed SLA" view, so the number and the list agree.
    k["late_now"] = one(db, f"SELECT count(DISTINCT t.id) AS n FROM ticket_sla_clocks c JOIN tickets t ON t.id = c.ticket_id WHERE t.{OPEN} AND c.completed_at IS NULL AND c.paused_at IS NULL AND (c.breached_at IS NOT NULL OR c.due_at < now()) AND {TT}", r)["n"]
    c = csat(db, r)
    return {kk: (f(v) if kk.startswith("avg") else v) for kk, v in k.items()} | {"csat": c["average"], "csat_count": c["count"]}


def csat(db: Session, r: Range) -> dict:
    x = one(db, f"SELECT avg(s.rating) AS average, count(s.rating) AS count FROM csat_surveys s JOIN tickets t ON t.id = s.ticket_id WHERE s.submitted_at >= :a AND s.submitted_at < :b AND {TT}", r)
    return {"average": f(x["average"]), "count": x["count"]}


def step(r: Range) -> str:
    days = (r.end - r.start).total_seconds() / 86400
    return "hour" if days <= 1.05 else "day" if days <= 31 else "week" if days <= 200 else "month"


def _series(r: Range) -> str:
    s = step(r)
    return f"SELECT generate_series(date_trunc('{s}', :a AT TIME ZONE :tz), date_trunc('{s}', (:b - interval '1 microsecond') AT TIME ZONE :tz), interval '1 {s}') AS d"


def volume(db: Session, r: Range) -> list[dict]:
    s = step(r)
    count = lambda col: f"SELECT date_trunc('{s}', {col} AT TIME ZONE :tz) AS d, count(*) AS n FROM tickets WHERE {col} >= :a AND {col} < :b AND {T} GROUP BY 1"  # noqa: E731
    return rows(db, f"WITH s AS ({_series(r)}), c AS ({count('created_at')}), x AS ({count('resolved_at')}) "
                    "SELECT s.d AS date, coalesce(c.n, 0) AS created, coalesce(x.n, 0) AS resolved FROM s LEFT JOIN c USING (d) LEFT JOIN x USING (d) ORDER BY 1", r)


def split(db: Session, r: Range, col: str, open_only: bool = False) -> list[dict]:
    where = OPEN if open_only else "created_at >= :a AND created_at < :b"
    return rows(db, f"SELECT {col} AS name, count(*) AS value FROM tickets WHERE {where} AND {T} GROUP BY 1 ORDER BY 2 DESC", r)


def by_category(db: Session, r: Range) -> list[dict]:
    return rows(db, f"SELECT coalesce(c.name, 'No category') AS name, count(*) AS value FROM tickets t LEFT JOIN ticket_categories c ON c.id = t.category_id "
                    f"WHERE t.created_at >= :a AND t.created_at < :b AND {TT} GROUP BY 1 ORDER BY 2 DESC LIMIT 10", r)


def sla(db: Session, r: Range) -> dict:
    """A clock is judged once it is finished or breached. Running clocks are not counted as met."""
    s = step(r)
    judged = f"""SELECT c.metric_type, coalesce(c.breached_at, c.completed_at) AS at, c.breached_at IS NOT NULL AS breached
        FROM ticket_sla_clocks c JOIN tickets t ON t.id = c.ticket_id WHERE {TT} AND (c.completed_at IS NOT NULL OR c.breached_at IS NOT NULL)
        AND coalesce(c.breached_at, c.completed_at) >= :a AND coalesce(c.breached_at, c.completed_at) < :b"""
    by = {x["metric_type"]: x for x in rows(db, f"SELECT metric_type, count(*) AS total, count(*) FILTER (WHERE breached) AS breached FROM ({judged}) j GROUP BY 1", r)}
    out = {}
    for m in ("response", "resolution"):
        x = by.get(m, {"total": 0, "breached": 0})
        out[m] = {"total": x["total"], "breached": x["breached"], "compliance": pct(x["total"] - x["breached"], x["total"])}
    total, bad = sum(v["total"] for v in out.values()), sum(v["breached"] for v in out.values())
    trend = rows(db, f"WITH s AS ({_series(r)}), j AS ({judged}), g AS (SELECT date_trunc('{s}', at AT TIME ZONE :tz) AS d, count(*) AS n, count(*) FILTER (WHERE breached) AS b FROM j GROUP BY 1) "
                     "SELECT s.d AS date, coalesce(g.b, 0) AS breaches, CASE WHEN g.n > 0 THEN round(100.0 * (g.n - g.b) / g.n, 1) END AS compliance FROM s LEFT JOIN g USING (d) ORDER BY 1", r)
    times = rows(db, f"""SELECT priority AS name, avg(extract(epoch FROM first_responded_at - created_at)) AS response,
        avg(extract(epoch FROM resolved_at - created_at)) AS resolution FROM tickets WHERE created_at >= :a AND created_at < :b AND {T} GROUP BY 1
        ORDER BY array_position(ARRAY['urgent','high','medium','low']::varchar[], priority)""", r)
    return out | {"total": total, "breached": bad, "compliance": pct(total - bad, total),
                  "trend": [x | {"compliance": f(x["compliance"])} for x in trend],
                  "by_priority": [x | {"response": f(x["response"]), "resolution": f(x["resolution"])} for x in times]}


def agents(db: Session, r: Range, only: UUID | None = None) -> list[dict]:
    q = rows(db, f"""SELECT m.id, u.full_name AS name, m.role, m.membership_status AS status, u.email,
        count(t.id) FILTER (WHERE t.{OPEN}) AS open, count(t.id) FILTER (WHERE t.created_at >= :a AND t.created_at < :b) AS assigned,
        count(t.id) FILTER (WHERE t.resolved_at >= :a AND t.resolved_at < :b) AS resolved,
        avg(extract(epoch FROM t.first_responded_at - t.created_at)) FILTER (WHERE t.first_responded_at >= :a AND t.first_responded_at < :b) AS response,
        avg(extract(epoch FROM t.resolved_at - t.created_at)) FILTER (WHERE t.resolved_at >= :a AND t.resolved_at < :b) AS resolution
        FROM organization_memberships m JOIN users u ON u.id = m.user_id
        LEFT JOIN tickets t ON t.assigned_agent_membership_id = m.id AND t.archived_at IS NULL
        WHERE m.role <> 'requester' AND (CAST(:only AS uuid) IS NULL OR m.id = :only)
        AND (CAST(:team AS uuid) IS NULL OR EXISTS (SELECT 1 FROM team_memberships tm WHERE tm.membership_id = m.id AND tm.team_id = :team))
        GROUP BY m.id, u.id ORDER BY resolved DESC, name""", r, only=only)
    s = {x["id"]: x for x in rows(db, """SELECT t.assigned_agent_membership_id AS id, count(*) AS n, count(*) FILTER (WHERE c.breached_at IS NOT NULL) AS b
        FROM ticket_sla_clocks c JOIN tickets t ON t.id = c.ticket_id WHERE t.archived_at IS NULL AND (c.completed_at IS NOT NULL OR c.breached_at IS NOT NULL)
        AND coalesce(c.breached_at, c.completed_at) >= :a AND coalesce(c.breached_at, c.completed_at) < :b GROUP BY 1""", r)}
    c = {x["id"]: x["v"] for x in rows(db, """SELECT t.assigned_agent_membership_id AS id, avg(s.rating) AS v FROM csat_surveys s JOIN tickets t ON t.id = s.ticket_id
        WHERE s.submitted_at >= :a AND s.submitted_at < :b GROUP BY 1""", r)}
    return [x | {"response": f(x["response"]), "resolution": f(x["resolution"]), "csat": f(c.get(x["id"])),
                 "sla": pct(s[x["id"]]["n"] - s[x["id"]]["b"], s[x["id"]]["n"]) if x["id"] in s else None} for x in q]


def teams(db: Session, r: Range) -> list[dict]:
    return rows(db, f"""SELECT g.id, g.name, count(t.id) FILTER (WHERE t.{OPEN}) AS open,
        count(t.id) FILTER (WHERE t.{OPEN} AND t.assigned_agent_membership_id IS NULL) AS unassigned,
        count(t.id) FILTER (WHERE t.resolved_at >= :a AND t.resolved_at < :b) AS resolved
        FROM teams g LEFT JOIN tickets t ON t.assigned_team_id = g.id AND t.archived_at IS NULL WHERE g.is_active AND (CAST(:team AS uuid) IS NULL OR g.id = :team)
        GROUP BY g.id ORDER BY open DESC, g.name""", r)


def tickets(db: Session, r: Range) -> dict:
    x = one(db, f"""SELECT count(*) FILTER (WHERE created_at >= :a AND created_at < :b) AS created, count(*) FILTER (WHERE resolved_at >= :a AND resolved_at < :b) AS resolved,
        count(*) FILTER (WHERE {OPEN}) AS open, count(*) FILTER (WHERE created_at < :a AND (resolved_at IS NULL OR resolved_at >= :a)) AS backlog_start,
        count(*) FILTER (WHERE created_at < :b AND (resolved_at IS NULL OR resolved_at >= :b)) AS backlog_end FROM tickets WHERE {T}""", r)
    x["reopened"] = one(db, f"SELECT count(*) AS n FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id WHERE e.event_type = 'reopened' AND e.created_at >= :a AND e.created_at < :b AND {TT}", r)["n"]
    return x | {"volume": volume(db, r), "by_category": by_category(db, r), "by_priority": split(db, r, "priority"),
                "by_status": split(db, r, "status"), "by_type": split(db, r, "ticket_type"), "by_source": split(db, r, "source")}


def customers(db: Session, r: Range) -> dict:
    top = rows(db, f"""SELECT c.id, c.company_name AS name, count(t.id) AS tickets, count(t.id) FILTER (WHERE t.{OPEN}) AS open, avg(s.rating) AS csat
        FROM customers c JOIN tickets t ON t.customer_id = c.id AND {TT} AND t.created_at >= :a AND t.created_at < :b LEFT JOIN csat_surveys s ON s.ticket_id = t.id
        GROUP BY c.id ORDER BY tickets DESC, name LIMIT 15""", r)
    s = step(r)
    trend = rows(db, f"""WITH s AS ({_series(r)}), g AS (SELECT date_trunc('{s}', s.submitted_at AT TIME ZONE :tz) AS d, avg(s.rating) AS v FROM csat_surveys s JOIN tickets t ON t.id = s.ticket_id
        WHERE s.submitted_at >= :a AND s.submitted_at < :b AND {TT} GROUP BY 1) SELECT s.d AS date, g.v AS csat FROM s LEFT JOIN g USING (d) ORDER BY 1""", r)
    ratings = {x["rating"]: x["n"] for x in rows(db, f"SELECT s.rating, count(*) AS n FROM csat_surveys s JOIN tickets t ON t.id = s.ticket_id WHERE s.submitted_at >= :a AND s.submitted_at < :b AND {TT} GROUP BY 1", r)}
    return {"csat": csat(db, r), "ratings": [{"name": str(i), "value": ratings.get(i, 0)} for i in range(1, 6)], "trend": [x | {"csat": f(x["csat"])} for x in trend],
            "top": [x | {"csat": f(x["csat"])} for x in top], "issues": by_category(db, r)}


def business(db: Session, r: Range, cost_per_hour: float | None, currency: str) -> dict:
    """Cost needs the hourly rate from Settings. Only tickets with a recorded handling time are counted."""
    x = one(db, f"""SELECT count(*) AS resolved, count(DISTINCT assigned_agent_membership_id) AS agents,
        coalesce(sum((custom_fields->>'handling_minutes')::numeric) FILTER (WHERE custom_fields ? 'handling_minutes'), 0) AS minutes,
        count(*) FILTER (WHERE custom_fields ? 'handling_minutes') AS timed FROM tickets WHERE resolved_at >= :a AND resolved_at < :b AND {T}""", r)
    minutes = float(x["minutes"])
    cost = round(minutes / 60 * cost_per_hour, 2) if cost_per_hour and x["timed"] else None
    return {"resolved": x["resolved"], "resolved_per_agent": round(x["resolved"] / x["agents"], 1) if x["agents"] else None, "handling_minutes": minutes,
            "timed_tickets": x["timed"], "cost_configured": bool(cost_per_hour), "cost_total": cost, "cost_per_ticket": round(cost / x["timed"], 2) if cost else None,
            "currency": currency, "teams": teams(db, r)}
