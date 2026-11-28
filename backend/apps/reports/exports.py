"""PDF, Excel and iCalendar exports."""

from __future__ import annotations

import datetime as dt
import io
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from timetable_core.timegrid import DAY_NAMES, fmt


def grid(entries: list[dict]) -> tuple[list[int], list[tuple[int, int]], dict]:
    days = sorted({e["weekday"] for e in entries}) or [1, 2, 3, 4, 5]
    slots = sorted({(e["start_min"], e["end_min"]) for e in entries})
    cells: dict[tuple, list[dict]] = {}
    for e in entries:
        cells.setdefault((e["weekday"], (e["start_min"], e["end_min"])), []).append(e)
    return days, slots, cells


def cell_text(items: list[dict], show: str) -> str:
    out = []
    for e in items:
        extra = {"batch": f"{e['room_code'] or '-'} · {', '.join(f['name'] for f in e['faculty'])}",
                 "faculty": f"{e['room_code'] or '-'} · {', '.join(b['name'] for b in e['batches'])}",
                 "room": f"{', '.join(b['name'] for b in e['batches'])} · {', '.join(f['name'] for f in e['faculty'])}"}[show]
        out.append(f"{e['course_code']} ({e['kind'][:3].title()})\n{extra}")
    return "\n\n".join(out)


def timetable_pdf(title: str, subtitle: str, entries: list[dict], show: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm,
                            bottomMargin=10 * mm, title=title)
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7, leading=8.5)
    days, slots, cells = grid(entries)
    data = [["Time"] + [DAY_NAMES[d] for d in days]]
    for slot in slots:
        data.append([f"{fmt(slot[0])}\n{fmt(slot[1])}"] + [
            Paragraph(cell_text(cells.get((d, slot), []), show).replace("\n", "<br/>"), small) for d in days])
    width = (landscape(A4)[0] - 20 * mm - 18 * mm) / len(days)
    table = Table(data, colWidths=[18 * mm] + [width] * len(days), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4f46e5")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
    ]))
    doc.build([Paragraph(title, styles["Title"]), Paragraph(subtitle, styles["Normal"]), Spacer(1, 4 * mm), table])
    return buf.getvalue()


def timetable_xlsx(title: str, entries: list[dict], show: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Timetable"
    days, slots, cells = grid(entries)
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Time"] + [DAY_NAMES[d] for d in days])
    for c in ws[2]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="4F46E5")
    for slot in slots:
        ws.append([f"{fmt(slot[0])}-{fmt(slot[1])}"] + [cell_text(cells.get((d, slot), []), show) for d in days])
    for row in ws.iter_rows(min_row=3):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 13
    for i in range(len(days)):
        ws.column_dimensions[chr(66 + i)].width = 30
    raw = wb.create_sheet("Classes")
    raw.append(["Day", "Start", "End", "Course", "Name", "Type", "Room", "Faculty", "Batches"])
    for e in sorted(entries, key=lambda e: (e["weekday"], e["start_min"])):
        raw.append([DAY_NAMES[e["weekday"]], fmt(e["start_min"]), fmt(e["end_min"]), e["course_code"], e["course_name"], e["kind"],
                    e["room_code"], ", ".join(f["name"] for f in e["faculty"]), ", ".join(b["name"] for b in e["batches"])])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def rows_xlsx(title: str, rows: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:30]
    if rows:
        keys = [k for k in rows[0] if not isinstance(rows[0][k], (dict, list))]
        ws.append([k.replace("_", " ").title() for k in keys])
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append([r[k] for k in keys])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _escape(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace(";", r"\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    raw = line.encode()
    if len(raw) <= 75:
        return line
    parts, chunk = [], b""
    for ch in line:
        b = ch.encode()
        if len(chunk) + len(b) > (75 if not parts else 74):
            parts.append(chunk.decode())
            chunk = b""
        chunk += b
    parts.append(chunk.decode())
    return "\r\n ".join(parts)


def schedule_ics(name: str, sessions: list[dict], tz_name: str, uid_domain: str = "timetable-engine") -> bytes:
    """RFC 5545 calendar; times converted from the institution's zone to UTC."""
    tz = ZoneInfo(tz_name)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Institution Timetable Engine//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_escape(name)}"]
    for s in sessions:
        if s["status"] in ("MOVED_AWAY", "COVERED"):
            continue
        day = dt.date.fromisoformat(s["date"])
        start = dt.datetime.combine(day, dt.time(s["start_min"] // 60, s["start_min"] % 60), tz).astimezone(dt.UTC)
        end = dt.datetime.combine(day, dt.time(s["end_min"] // 60, s["end_min"] % 60), tz).astimezone(dt.UTC)
        desc = f"{s['course_name']} ({s['kind'].lower()})\\nFaculty: {', '.join(f['name'] for f in s['faculty'])}" \
               f"\\nBatches: {', '.join(b['name'] for b in s['batches'])}"
        if s["note"]:
            desc += f"\\n{s['note']}"
        lines += ["BEGIN:VEVENT", f"UID:{s['key']}@{uid_domain}", f"DTSTAMP:{stamp}",
                  f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"DTEND:{end:%Y%m%dT%H%M%SZ}",
                  _fold(f"SUMMARY:{_escape(s['course_code'] + ' ' + s['course_name'])}"),
                  _fold(f"LOCATION:{_escape(s['room_code'] or '')}"),
                  _fold("DESCRIPTION:" + desc.replace(",", "\\,").replace(";", r"\;")),
                  f"STATUS:{'CANCELLED' if s['status'] == 'CANCELLED' else 'CONFIRMED'}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode()
