"""PDF reports."""
import io
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models import Organization

INK, LINE = colors.HexColor("#0F172A"), colors.HexColor("#CBD5E1")


def hours(seconds: float | None) -> str:
    if seconds is None:
        return "No data"
    m = int(seconds // 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m < 2880 else f"{m // 1440} d {m % 1440 // 60} h"


def _val(v) -> str:
    return "No data" if v is None else str(v)


def _build(title: str, sub: str, sections: list) -> bytes:
    s = getSampleStyleSheet()
    for n in ("Title", "Heading2", "BodyText"):
        s[n].textColor = INK
    s["Title"].alignment, s["Title"].fontSize = 0, 18
    flow = [Paragraph(escape(title), s["Title"]), Paragraph(escape(sub), s["BodyText"]), Spacer(1, 5 * mm)]
    for head, content in sections:
        flow.append(Paragraph(escape(head), s["Heading2"]))
        if isinstance(content, str):
            flow.append(Paragraph(escape(content).replace("\n", "<br/>") or "Not recorded", s["BodyText"]))
        elif len(content) < 2:
            flow.append(Paragraph("No data for this period.", s["BodyText"]))
        else:
            t = Table([[Paragraph(escape(_val(c)), s["BodyText"]) for c in r] for r in content], repeatRows=1, hAlign="LEFT", colWidths=[174 * mm / len(content[0])] * len(content[0]))
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECF1")), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow.append(t)
        flow.append(Spacer(1, 4 * mm))
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=title, author="SupportIQ").build(flow)
    return out.getvalue()


def _t(v: datetime | None, tz: ZoneInfo) -> str:
    return v.astimezone(tz).strftime("%d %b %Y, %H:%M") if v else "Not yet"


def incident_pdf(o: Organization, i: dict) -> bytes:
    tz = ZoneInfo(o.timezone)
    took = hours((i["resolved_at"] - i["detected_at"]).total_seconds()) if i["resolved_at"] else "Still open"
    facts = [["Severity", "Status", "Owner", "Detected", "Resolved", "Duration"],
             [i["severity"].upper().replace("SEV", "SEV-"), i["status"], i["owner"]["name"] if i["owner"] else "Nobody", _t(i["detected_at"], tz), _t(i["resolved_at"], tz), took]]
    return _build(f"{i['ref']}: {i['title']}", f"Post-incident report, {o.name}. Times are in {o.timezone}.", [
        ("Facts", facts), ("What happened", i["description"]), ("Root cause", i["root_cause"] or ""), ("Resolution", i["resolution_notes"] or ""),
        ("Timeline", [["Time", "Update", "By"]] + [[_t(u["at"], tz), u["message"], u["by"] or "System"] for u in i["timeline"]]),
        ("Affected tickets", [["Ticket", "Subject", "Status"]] + [[t["ref"], t["subject"], t["status"]] for t in i["tickets"]])])


def tables(name: str, d: dict) -> list[tuple[str, list[list]]]:
    """The rows behind each report. The CSV and the PDF are both made from these, so they always agree."""
    if name == "tickets":
        t = d
        return [("Totals", [["Measure", "Value"]] + [[k.replace("_", " ").capitalize(), t[k]] for k in ("created", "resolved", "open", "reopened", "backlog_start", "backlog_end")]),
                ("Volume", [["Date", "Created", "Resolved"]] + [[x["date"].strftime("%Y-%m-%d %H:%M" if x["date"].hour else "%Y-%m-%d"), x["created"], x["resolved"]] for x in t["volume"]]),
                *[(f"By {k}", [[k.capitalize(), "Tickets"]] + [[x["name"].replace("_", " "), x["value"]] for x in t[f"by_{k}"]]) for k in ("category", "priority", "status")]]
    if name == "sla":
        return [("Compliance", [["Measure", "Judged", "Missed", "Compliance %"]] + [[m.capitalize(), d[m]["total"], d[m]["breached"], d[m]["compliance"]] for m in ("response", "resolution")]),
                ("Average times", [["Priority", "First response", "Resolution"]] + [[x["name"], hours(x["response"]), hours(x["resolution"])] for x in d["by_priority"]]),
                ("Trend", [["Date", "Missed", "Compliance %"]] + [[x["date"].strftime("%Y-%m-%d"), x["breaches"], x["compliance"]] for x in d["trend"]])]
    if name == "agents":
        return [("Agents", [["Agent", "Open", "Assigned", "Resolved", "First response", "Resolution", "SLA %", "CSAT"]] +
                 [[x["name"], x["open"], x["assigned"], x["resolved"], hours(x["response"]), hours(x["resolution"]), x["sla"], x["csat"]] for x in d["agents"]])]
    return [("Satisfaction", [["Rating", "Answers"]] + [[x["name"], x["value"]] for x in d["ratings"]]),
            ("Busiest customers", [["Customer", "Tickets", "Open", "CSAT"]] + [[x["name"], x["tickets"], x["open"], x["csat"]] for x in d["top"]]),
            ("Most reported issues", [["Category", "Tickets"]] + [[x["name"], x["value"]] for x in d["issues"]])]


def analytics_pdf(o: Organization, name: str, start: datetime, end: datetime, d: dict) -> bytes:
    tz = ZoneInfo(o.timezone)
    return _build(f"{name.upper() if name == 'sla' else name.capitalize()} report", f"{o.name}, {start.astimezone(tz):%d %b %Y} to {end.astimezone(tz):%d %b %Y}. Times are in {o.timezone}.", tables(name, d))
