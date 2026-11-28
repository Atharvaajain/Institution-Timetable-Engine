"""Read-only tools for the timetable chatbot.

All queries run on the `readonly` database alias, i.e. the SELECT-only PostgreSQL role with row-level security.
The institution comes from the authenticated user and is set as `app.institution_id` on that connection; the
language model only chooses which tool to call and with which arguments, it never writes SQL.
"""

from __future__ import annotations

import datetime as dt

from django.db import connections
from django.db.models import Q

from apps.academics.models import (
    AvailabilityKind,
    Batch,
    Course,
    Faculty,
    FacultyAvailability,
    Room,
    RoomUnavailability,
)
from apps.substitutions.effective import effective_schedule
from apps.substitutions.models import LeaveRequest, SessionOverride
from timetable_core.timegrid import DAY_NAMES, fmt, overlaps, parse_hhmm

RO = "readonly"


class ToolError(Exception):
    pass


class ToolUnavailable(Exception):
    """The SELECT-only connection is not configured: fail closed, never fall back to the read/write connection."""


def bind(institution_id) -> None:
    from django.db import DatabaseError

    try:
        with connections[RO].cursor() as cur:
            cur.execute("SELECT set_config('app.institution_id', %s, false)", [str(institution_id)])
    except DatabaseError as exc:
        raise ToolUnavailable("Read-only data access is not configured on this server.") from exc


def _date(value, default=None) -> dt.date:
    if not value:
        if default:
            return default
        raise ToolError("A date is required (YYYY-MM-DD).")
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ToolError(f"Invalid date '{value}'. Use YYYY-MM-DD.") from exc


def _minutes(value) -> int:
    try:
        return parse_hhmm(str(value))
    except (ValueError, IndexError) as exc:
        raise ToolError(f"Invalid time '{value}'. Use HH:MM.") from exc


def _one(model, query, fields):
    q = Q()
    for f in fields:
        q |= Q(**{f"{f}__iexact": query})
    found = list(model.objects.using(RO).filter(q)[:2])
    if not found:
        q = Q()
        for f in fields:
            q |= Q(**{f"{f}__icontains": query})
        found = list(model.objects.using(RO).filter(q)[:6])
    if not found:
        raise ToolError(f"No {model._meta.verbose_name} matches '{query}'.")
    if len(found) > 1 and not any(getattr(x, fields[0]).lower() == str(query).lower() for x in found):
        names = ", ".join(str(getattr(x, fields[0])) for x in found)
        raise ToolError(f"'{query}' is ambiguous: {names}. Please be more specific.")
    return found[0]


def _compact(s: dict) -> dict:
    return {"date": s["date"], "day": DAY_NAMES.get(s["weekday"], ""), "time": f"{fmt(s['start_min'])}-{fmt(s['end_min'])}",
            "course": f"{s['course_code']} {s['course_name']}", "type": s["kind"].lower(), "room": s["room_code"],
            "faculty": [f["name"] for f in s["faculty"]], "batches": [b["name"] for b in s["batches"]],
            "change": s["status"], "note": s["note"] or None}


def schedule(ctx, date_from=None, date_to=None, batch=None, faculty=None, room=None):
    start = _date(date_from, ctx["today"])
    end = _date(date_to, start)
    if (end - start).days > 14 or end < start:
        raise ToolError("Ask for at most two weeks at a time.")
    kwargs = {}
    if batch:
        kwargs["batch_ids"] = [_one(Batch, batch, ["name", "code"]).id]
    if faculty:
        kwargs["faculty_id"] = _one(Faculty, faculty, ["full_name", "employee_code"]).id
    if room:
        kwargs["room_id"] = _one(Room, room, ["code", "name"]).id
    if not kwargs:
        raise ToolError("Say which batch, faculty member or room you mean.")
    rows = effective_schedule(ctx["institution_id"], start, end, using=RO, **kwargs)
    return {"from": start.isoformat(), "to": end.isoformat(), "classes": [_compact(s) for s in rows][:80]}


def free_rooms(ctx, date=None, start_time=None, end_time=None, min_capacity=0, room_type=None):
    d = _date(date, ctx["today"])
    if not start_time or not end_time:
        raise ToolError("Give a start and end time (HH:MM).")
    a, b = _minutes(start_time), _minutes(end_time)
    if a >= b:
        raise ToolError("The end time must be after the start time.")
    busy = {s["room"] for s in effective_schedule(ctx["institution_id"], d, d, include_cancelled=False, using=RO)
            if overlaps(s["start_min"], s["end_min"], a, b)}
    busy |= {str(r) for r in RoomUnavailability.objects.using(RO).filter(
        weekday=d.isoweekday(), start_min__lt=b, end_min__gt=a).values_list("room_id", flat=True)}
    rooms = Room.objects.using(RO).filter(is_active=True, capacity__gte=int(min_capacity or 0))
    if room_type:
        rooms = rooms.filter(room_type__iexact=room_type)
    free = [{"room": r.code, "name": r.name, "type": r.room_type, "capacity": r.capacity, "building": r.building}
            for r in rooms.order_by("code") if str(r.id) not in busy]
    return {"date": d.isoformat(), "from": fmt(a), "to": fmt(b), "free_rooms": free}


def faculty_availability(ctx, faculty, date=None):
    f = _one(Faculty, faculty, ["full_name", "employee_code"])
    d = _date(date, ctx["today"])
    classes = [_compact(s) for s in effective_schedule(ctx["institution_id"], d, d, faculty_id=f.id, using=RO)
               if s["status"] not in ("CANCELLED", "MOVED_AWAY", "COVERED")]
    rules = FacultyAvailability.objects.using(RO).filter(faculty=f, weekday=d.isoweekday(), kind=AvailabilityKind.UNAVAILABLE)
    leave = LeaveRequest.objects.using(RO).filter(faculty=f, status="APPROVED", start_date__lte=d, end_date__gte=d).exists()
    return {"faculty": f.full_name, "date": d.isoformat(), "on_leave": leave, "teaching": classes,
            "unavailable": [f"{fmt(r.start_min)}-{fmt(r.end_min)}" for r in rules]}


def substitutions(ctx, date_from=None, date_to=None):
    start = _date(date_from, ctx["today"])
    end = _date(date_to, start + dt.timedelta(days=6))
    rows = (SessionOverride.objects.using(RO).filter(status="ACTIVE", date__range=(start, end))
            .select_related("entry__course", "substitute_faculty", "new_room").order_by("date"))
    return {"changes": [{"date": o.date.isoformat(), "class": o.entry.course.code, "time": f"{fmt(o.entry.start_min)}",
                         "change": o.get_kind_display(), "substitute": o.substitute_faculty.full_name if o.substitute_faculty else None,
                         "new_room": o.new_room.code if o.new_room else None,
                         "new_time": f"{o.new_date} {fmt(o.new_start_min)}" if o.new_date else None} for o in rows[:100]]}


def find(ctx, entity, query=""):
    models = {"batch": (Batch, ["name", "code"]), "faculty": (Faculty, ["full_name", "employee_code"]),
              "room": (Room, ["code", "name"]), "course": (Course, ["code", "name"])}
    if entity not in models:
        raise ToolError("Entity must be one of batch, faculty, room, course.")
    model, fields = models[entity]
    q = Q()
    for f in fields:
        q |= Q(**{f"{f}__icontains": query})
    return {"matches": [str(getattr(x, fields[0])) + (f" ({getattr(x, fields[1])})" if len(fields) > 1 else "")
                        for x in model.objects.using(RO).filter(q)[:25]]}


TOOLS = {
    "schedule": (schedule, "Classes (with substitutions/room changes) for a batch, faculty member or room over dates.",
                 {"date_from": "string", "date_to": "string", "batch": "string", "faculty": "string", "room": "string"}),
    "free_rooms": (free_rooms, "Rooms that are free on a date between two times.",
                   {"date": "string", "start_time": "string", "end_time": "string", "min_capacity": "integer", "room_type": "string"}),
    "faculty_availability": (faculty_availability, "Whether a faculty member is teaching, unavailable or on leave on a date.",
                             {"faculty": "string", "date": "string"}),
    "substitutions": (substitutions, "Date-specific changes (substitutes, room changes, moves, cancellations).",
                      {"date_from": "string", "date_to": "string"}),
    "find": (find, "Look up batches, faculty, rooms or courses by name.", {"entity": "string", "query": "string"}),
}
REQUIRED = {"faculty_availability": ["faculty"], "find": ["entity"], "free_rooms": ["start_time", "end_time"]}


def schemas() -> list[dict]:
    return [{"name": n, "description": d, "parameters": {"type": "object", "properties": {k: {"type": t} for k, t in p.items()},
                                                          "required": REQUIRED.get(n, [])}} for n, (_, d, p) in TOOLS.items()]


def run(name: str, args: dict, *, institution_id, today: dt.date) -> dict:
    if name not in TOOLS:
        raise ToolError(f"Unknown tool '{name}'.")
    fn, _, params = TOOLS[name]
    clean = {k: v for k, v in (args or {}).items() if k in params and v not in (None, "")}
    bind(institution_id)
    try:
        return fn({"institution_id": institution_id, "today": today}, **clean)
    except TypeError as exc:
        raise ToolError(f"Missing information for {name}.") from exc
