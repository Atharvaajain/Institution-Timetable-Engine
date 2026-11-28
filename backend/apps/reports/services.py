from __future__ import annotations

import datetime as dt
from collections import defaultdict

from apps.academics.models import Faculty, Room
from apps.substitutions.models import LeaveRequest, SessionOverride
from apps.timetables import adapters, services  # noqa: F401
from apps.timetables.models import EntryFaculty, TimetableVersion
from timetable_core.candidates import union_minutes
from timetable_core.timegrid import DAY_NAMES, periods_for_day
from timetable_core.validator import validate as core_validate


def teaching_window_minutes(version: TimetableVersion) -> int:
    """Minutes per week during which at least one shift of the term runs classes (rooms' available time)."""
    term = version.timetable.term
    intervals = [(p.day, p.start, p.end) for sh in term.shifts.all() for d in sh.to_core().working_days
                 for p in periods_for_day(sh.to_core(), d)]
    return union_minutes(intervals)


def room_utilization(version: TimetableVersion) -> dict:
    available = teaching_window_minutes(version) or 1
    booked = defaultdict(lambda: {"minutes": 0, "sessions": 0, "by_day": defaultdict(int)})
    for e in version.entries.all():
        if e.room_id:
            b = booked[e.room_id]
            b["minutes"] += e.end_min - e.start_min
            b["sessions"] += 1
            b["by_day"][DAY_NAMES[e.weekday]] += e.end_min - e.start_min
    rows = []
    for r in Room.objects.filter(institution_id=version.institution_id).filter(is_active=True) | Room.objects.filter(id__in=list(booked)):
        b = booked.get(r.id, {"minutes": 0, "sessions": 0, "by_day": {}})
        rows.append({"room": r.code, "name": r.name, "type": r.room_type, "capacity": r.capacity, "sessions": b["sessions"],
                     "booked_hours": round(b["minutes"] / 60, 1), "available_hours": round(available / 60, 1),
                     "utilization": round(100 * b["minutes"] / available, 1), "by_day": dict(b["by_day"])})
    rows.sort(key=lambda x: -x["utilization"])
    avg = round(sum(x["utilization"] for x in rows) / len(rows), 1) if rows else 0
    return {"version": str(version.id), "available_hours_per_room": round(available / 60, 1), "average_utilization": avg,
            "rows": rows}


def faculty_workload(version: TimetableVersion) -> dict:
    load = defaultdict(lambda: {"periods": 0, "minutes": 0, "by_day": defaultdict(int)})
    for link in EntryFaculty.objects.filter(version=version).select_related("entry"):
        x = load[link.faculty_id]
        x["periods"] += link.entry.period_count
        x["minutes"] += link.end_min - link.start_min
        x["by_day"][DAY_NAMES[link.weekday]] += link.entry.period_count
    since = dt.date.today() - dt.timedelta(days=30)
    subs = defaultdict(int)
    for fid in SessionOverride.objects.filter(institution_id=version.institution_id, status="ACTIVE", date__gte=since,
                                              substitute_faculty__isnull=False).values_list("substitute_faculty_id", flat=True):
        subs[fid] += 1
    leaves = defaultdict(int)
    for fid in LeaveRequest.objects.filter(institution_id=version.institution_id, status="APPROVED",
                                           end_date__gte=since).values_list("faculty_id", flat=True):
        leaves[fid] += 1
    rows = []
    for f in Faculty.objects.filter(institution_id=version.institution_id, is_active=True).select_related("department"):
        x = load.get(f.id, {"periods": 0, "minutes": 0, "by_day": {}})
        peak = max(x["by_day"].values(), default=0)
        flags = []
        if f.max_periods_per_week and x["periods"] > f.max_periods_per_week:
            flags.append("over weekly limit")
        if f.max_periods_per_day and peak > f.max_periods_per_day:
            flags.append("over daily limit")
        if x["periods"] == 0:
            flags.append("no classes")
        rows.append({"faculty": f.full_name, "code": f.employee_code, "department": f.department.code if f.department else "",
                     "periods": x["periods"], "hours": round(x["minutes"] / 60, 1), "peak_day": peak,
                     "max_per_week": f.max_periods_per_week, "by_day": dict(x["by_day"]), "substitutions_30d": subs.get(f.id, 0),
                     "absences_30d": leaves.get(f.id, 0), "flags": flags})
    rows.sort(key=lambda r: -r["periods"])
    periods = [r["periods"] for r in rows if r["periods"]]
    return {"version": str(version.id), "average_periods": round(sum(periods) / len(periods), 1) if periods else 0,
            "rows": rows}


def compliance(version: TimetableVersion) -> dict:
    problem, sessions = adapters.problem_for_version(version)
    report = core_validate(problem, sessions)
    by_code = defaultdict(lambda: {"severity": "", "count": 0, "examples": []})
    for v in report.violations:
        x = by_code[v.code]
        x["severity"], x["count"] = v.severity, x["count"] + 1
        if len(x["examples"]) < 3:
            x["examples"].append(v.message)
    integrity = None
    if version.status == TimetableVersion.Status.PUBLISHED:
        integrity = adapters.content_hash(sessions) == version.content_hash
    return {"version": str(version.id), "number": version.number, "status": version.status, "is_valid": report.is_valid,
            "is_publishable": report.is_publishable, "metrics": report.metrics, "integrity_hash_matches": integrity,
            "rules": [{"code": k, **v} for k, v in sorted(by_code.items(), key=lambda kv: (kv[1]["severity"] != "HARD", kv[0]))]}
