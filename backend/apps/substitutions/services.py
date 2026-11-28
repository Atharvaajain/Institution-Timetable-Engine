"""Emergency substitutions. Changes are date-specific overrides; the published timetable is never modified.

Every override is checked by applying it to the effective schedule of the affected date(s) and running the
shared validator: it is rejected if it creates a clash for any faculty member, room or batch.
"""

from __future__ import annotations

import datetime as dt

from django.db import transaction

from apps.academics.models import (
    AvailabilityKind,
    Faculty,
    FacultyAvailability,
    Room,
    RoomUnavailability,
    TeachingAssignment,
)
from apps.notifications.models import Notification
from apps.notifications.services import faculty_users, notify, students_of
from apps.timetables.adapters import build_problem
from timetable_core.candidates import room_fits, slot_blocks
from timetable_core.domain import HARD, Session
from timetable_core.timegrid import fmt, overlaps
from timetable_core.validator import validate

from .effective import day_plan, effective_schedule
from .models import LeaveRequest, SessionOverride

INACTIVE = ("CANCELLED", "MOVED_AWAY")


class SubstitutionError(Exception):
    def __init__(self, detail, status=400, violations=None):
        super().__init__(detail)
        self.detail, self.status, self.violations = detail, status, violations or []


def _core(s: dict) -> Session:
    return Session(s["key"], s["assignment"], s["weekday"], s["start_min"], s["end_min"], s["room"],
                   tuple(sorted(f["id"] for f in s["faculty"])), tuple(sorted(b["id"] for b in s["batches"])),
                   s["elective_group"])


def _problem(term, sessions):
    return build_problem(term, assignment_ids={s["assignment"] for s in sessions},
                         room_ids={s["room"] for s in sessions if s["room"]},
                         faculty_ids={f["id"] for s in sessions for f in s["faculty"]})


def _clashes(term, day_sessions: list[dict], changed_keys: set) -> list[str]:
    live = [s for s in day_sessions if s["status"] not in INACTIVE]
    report = validate(_problem(term, live), [_core(s) for s in live], completeness=False)
    return [v.message for v in report.violations if v.severity == HARD and set(v.session_ids) & changed_keys]


def session_on(institution_id, entry_id, date: dt.date) -> dict:
    found = [s for s in effective_schedule(institution_id, date, date, entry_id=entry_id)
             if s["date"] == date.isoformat() and not s["key"].endswith(":moved")]
    if not found:
        raise SubstitutionError("This class does not take place on that date (check the published timetable and calendar).", 404)
    return found[0]


def on_leave(faculty_id, date: dt.date, start: int, end: int) -> LeaveRequest | None:
    for lv in LeaveRequest.objects.filter(faculty_id=faculty_id, status=LeaveRequest.Status.APPROVED,
                                          start_date__lte=date, end_date__gte=date):
        if lv.start_min is None or overlaps(start, end, lv.start_min, lv.end_min):
            return lv
    return None


def _audience(assignment: TeachingAssignment) -> int:
    return assignment.student_count or sum(b.strength for b in assignment.batches.all())


def free_rooms(institution_id, entry_id, date: dt.date, start=None, end=None) -> list[dict]:
    s = session_on(institution_id, entry_id, date)
    start, end = start if start is not None else s["start_min"], end if end is not None else s["end_min"]
    a = TeachingAssignment.objects.prefetch_related("batches").get(pk=s["assignment"])
    size = _audience(a)
    busy = {x["room"] for x in effective_schedule(institution_id, date, date, include_cancelled=False)
            if x["key"] != s["key"] and overlaps(x["start_min"], x["end_min"], start, end)}
    closed = {str(r) for r in RoomUnavailability.objects.filter(
        institution_id=institution_id, weekday=s["weekday"], start_min__lt=end, end_min__gt=start).values_list("room_id", flat=True)}
    busy |= closed
    rooms = Room.objects.filter(institution_id=institution_id, is_active=True, room_type=a.room_type, capacity__gte=size)
    return [{"id": str(r.id), "code": r.code, "name": r.name, "capacity": r.capacity, "building": r.building}
            for r in rooms.order_by("capacity", "code")
            if str(r.id) not in busy and str(r.id) != s["room"] and set(a.required_features) <= set(r.features)]


def suggest_substitutes(institution_id, entry_id, date: dt.date) -> dict:
    s = session_on(institution_id, entry_id, date)
    a = TeachingAssignment.objects.select_related("course").prefetch_related("batches").get(pk=s["assignment"])
    day = effective_schedule(institution_id, date, date, include_cancelled=False)
    absent = {f["id"] for f in s["original_faculty"]}
    weekday, start, end, periods = s["weekday"], s["start_min"], s["end_min"], s["period_count"]
    batch_ids = {b["id"] for b in s["batches"]}
    since = date - dt.timedelta(days=30)
    recent = {}
    for fid in SessionOverride.objects.filter(institution_id=institution_id, status="ACTIVE", substitute_faculty__isnull=False,
                                              date__range=(since, date)).values_list("substitute_faculty_id", flat=True):
        recent[str(fid)] = recent.get(str(fid), 0) + 1
    teaches_batch = {str(x) for x in TeachingAssignment.objects.filter(term=a.term, batches__in=batch_ids)
                     .values_list("faculty", flat=True)}
    unavailable = {}
    for av in FacultyAvailability.objects.filter(institution_id=institution_id, weekday=weekday):
        if overlaps(start, end, av.start_min, av.end_min):
            unavailable.setdefault(str(av.faculty_id), set()).add(av.kind)
    out = []
    for f in Faculty.objects.filter(institution_id=institution_id, is_active=True).prefetch_related("qualified_courses"):
        fid = str(f.id)
        if fid in absent or fid in {x["id"] for x in s["faculty"]}:
            continue
        mine = [x for x in day if any(y["id"] == fid for y in x["faculty"])]
        load = sum(x["period_count"] for x in mine)
        blockers = []
        if any(overlaps(x["start_min"], x["end_min"], start, end) for x in mine):
            blockers.append("teaching another class at this time")
        if AvailabilityKind.UNAVAILABLE in unavailable.get(fid, set()):
            blockers.append("marked unavailable at this time")
        if on_leave(f.id, date, start, end):
            blockers.append("on approved leave")
        if f.max_periods_per_day is not None and load + periods > f.max_periods_per_day:
            blockers.append(f"would exceed {f.max_periods_per_day} periods today")
        qualified = a.course_id in {c.id for c in f.qualified_courses.all()}
        reasons, score = [], 0
        if qualified:
            score += 50
            reasons.append("qualified for this course")
        if a.course.department_id and f.department_id == a.course.department_id:
            score += 20
            reasons.append("same department")
        if fid in teaches_batch:
            score += 15
            reasons.append("already teaches this batch")
        if AvailabilityKind.AVOID in unavailable.get(fid, set()):
            score -= 10
            reasons.append("prefers not to teach now")
        score -= 5 * load + 3 * recent.get(fid, 0)
        reasons.append(f"{load} period(s) today, {recent.get(fid, 0)} substitution(s) in 30 days")
        out.append({"faculty": fid, "name": f.full_name, "department": str(f.department_id) if f.department_id else None,
                    "designation": f.designation, "eligible": not blockers, "score": score, "reasons": reasons,
                    "blockers": blockers, "load_today": load})
    out.sort(key=lambda c: (not c["eligible"], -c["score"], c["name"]))
    return {"session": s, "candidates": out}


def free_slots(institution_id, entry_id, date: dt.date, target_date: dt.date) -> list[dict]:
    """Where the class could be moved on `target_date` without clashing (shared validator per candidate)."""
    s = session_on(institution_id, entry_id, date)
    plan = day_plan(institution_id, target_date, target_date).get(target_date)
    if not plan or not plan["weekday"]:
        raise SubstitutionError("No classes run on the target date (outside the term or a holiday).")
    day = [x for x in effective_schedule(institution_id, target_date, target_date, include_cancelled=False) if x["entry"] != s["entry"]]
    problem = _problem(plan["term"], day + [s])
    req = problem.requirements[s["assignment"]]
    base = [_core(x) for x in day]
    out = []
    for b in slot_blocks(problem, req):
        if b.day != plan["weekday"] or (target_date == date and b.start == s["start_min"]):
            continue
        moved = _core({**s, "key": "candidate", "weekday": b.day, "start_min": b.start, "end_min": b.end})
        rep = validate(problem, base + [moved], completeness=False)
        hard = [v for v in rep.violations if v.severity == HARD and "candidate" in v.session_ids]
        room = None
        if hard and all(v.code in ("ROOM_CLASH", "ROOM_UNAVAILABLE") for v in hard):
            busy = {x.room_id for x in base if overlaps(x.start, x.end, b.start, b.end)}
            room = next(({"id": r.id, "code": r.name} for r in sorted(problem.rooms.values(), key=lambda r: r.capacity)
                         if r.id not in busy and room_fits(problem, req, r)
                         and not any(iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in r.unavailable)), None)
        if not hard or room:
            out.append({"date": target_date.isoformat(), "start_min": b.start, "end_min": b.end,
                        "label": f"{fmt(b.start)}–{fmt(b.end)}", "room": room})
    return out


def _notify_override(ov: SessionOverride, s: dict):
    when = f"{ov.date:%a %d %b} {fmt(s['start_min'])}"
    if ov.kind == SessionOverride.Kind.SUBSTITUTE:
        title = f"{s['course_code']} on {when}: {ov.substitute_faculty.full_name} will take the class"
    elif ov.kind == SessionOverride.Kind.ROOM_CHANGE:
        title = f"{s['course_code']} on {when} moves to room {ov.new_room.code}"
    elif ov.kind == SessionOverride.Kind.MOVE:
        title = f"{s['course_code']} on {when} is rescheduled to {ov.new_date:%a %d %b} {fmt(ov.new_start_min)}"
    else:
        title = f"{s['course_code']} on {when} is cancelled"
    kind = {"SUBSTITUTE": Notification.Kind.SUBSTITUTION, "ROOM_CHANGE": Notification.Kind.ROOM_CHANGE,
            "MOVE": Notification.Kind.MOVED, "CANCEL": Notification.Kind.CANCELLED}[ov.kind]
    payload = {"override": str(ov.id), "entry": str(ov.entry_id), "date": ov.date.isoformat()}
    users = students_of([b["id"] for b in s["batches"]]) + faculty_users([f["id"] for f in s["original_faculty"]])
    if ov.substitute_faculty_id:
        users += faculty_users([ov.substitute_faculty_id])
    notify(users, kind=kind, title=title, body=ov.reason, payload=payload)


def create_override(*, institution_id, entry_id, date: dt.date, kind: str, user, substitute=None, new_room=None,
                    new_date=None, new_start_min=None, reason="", leave=None) -> SessionOverride:
    with transaction.atomic():
        s = session_on(institution_id, entry_id, date)
        if s["override"]:
            raise SubstitutionError("This class already has a change on that date. Revoke it first.", 409)
        changed, new_end = dict(s), None
        if kind == SessionOverride.Kind.SUBSTITUTE:
            if substitute is None:
                raise SubstitutionError("Choose a substitute faculty member.")
            if str(substitute.id) in {f["id"] for f in s["faculty"]}:
                raise SubstitutionError("The substitute already teaches this class.")
            if on_leave(substitute.id, date, s["start_min"], s["end_min"]):
                raise SubstitutionError(f"{substitute.full_name} is on leave at that time.")
            changed["faculty"] = [{"id": str(substitute.id), "name": substitute.full_name}]
        elif kind == SessionOverride.Kind.ROOM_CHANGE and new_room is None:
            raise SubstitutionError("Choose the new room.")
        if new_room is not None:
            changed["room"], changed["room_code"] = str(new_room.id), new_room.code
        affected = {date: changed}
        if kind == SessionOverride.Kind.MOVE:
            new_date = new_date or date
            if new_start_min is None:
                raise SubstitutionError("Choose the new start time.")
            target = day_plan(institution_id, new_date, new_date).get(new_date)
            if not target or not target["weekday"]:
                raise SubstitutionError("No classes run on the new date (outside the term or a holiday).")
            if new_date < dt.date.today():
                raise SubstitutionError("A class cannot be moved into the past.")
            duration = s["end_min"] - s["start_min"]
            moved = {**changed, "key": f"{s['entry']}:{new_date}:moved", "weekday": target["weekday"],
                     "start_min": new_start_min, "end_min": new_start_min + duration, "date": new_date.isoformat()}
            affected = {new_date: moved}
            new_end = new_start_min + duration
        for d, sess in affected.items():
            others = [x for x in effective_schedule(institution_id, d, d, include_cancelled=False) if x["entry"] != s["entry"]]
            if kind != SessionOverride.Kind.CANCEL:
                problems = _clashes(day_plan(institution_id, d, d)[d]["term"], others + [sess], {sess["key"]})
                if problems:
                    raise SubstitutionError("This change would create a clash.", 422, problems)
        ov = SessionOverride.objects.create(
            institution_id=institution_id, entry_id=entry_id, date=date, kind=kind, substitute_faculty=substitute,
            new_room=new_room, new_date=new_date if kind == SessionOverride.Kind.MOVE else None,
            new_start_min=new_start_min if kind == SessionOverride.Kind.MOVE else None,
            new_end_min=new_end if kind == SessionOverride.Kind.MOVE else None, reason=reason, leave=leave, created_by=user)
        transaction.on_commit(lambda: _notify_override(ov, s))
        return ov


def revoke_override(ov: SessionOverride, user) -> SessionOverride:
    if ov.status != SessionOverride.Status.ACTIVE:
        raise SubstitutionError("This change was already revoked.")
    ov.status = SessionOverride.Status.REVOKED
    ov.save(update_fields=["status", "updated_at"])
    s = session_on(ov.institution_id, ov.entry_id, ov.date)
    users = students_of([b["id"] for b in s["batches"]]) + faculty_users(
        [f["id"] for f in s["original_faculty"]] + ([ov.substitute_faculty_id] if ov.substitute_faculty_id else []))
    notify(users, kind=Notification.Kind.GENERAL, title=f"{s['course_code']} on {ov.date:%a %d %b} is back to the regular timetable",
           payload={"entry": str(ov.entry_id), "date": ov.date.isoformat()})
    return ov


def affected_sessions(leave: LeaveRequest) -> list[dict]:
    fid = str(leave.faculty_id)
    out = []
    for s in effective_schedule(leave.institution_id, leave.start_date, leave.end_date, faculty_id=fid):
        if s["key"].endswith(":moved") or not any(f["id"] == fid for f in s["original_faculty"]):
            continue
        if leave.start_min is not None and not overlaps(s["start_min"], s["end_min"], leave.start_min, leave.end_min):
            continue
        s["resolved"] = s["status"] in ("COVERED", "SUBSTITUTED", "CANCELLED", "MOVED_AWAY")
        out.append(s)
    return out


def review_leave(leave: LeaveRequest, *, approve: bool, user, note="") -> LeaveRequest:
    from django.utils import timezone

    if leave.status != LeaveRequest.Status.PENDING:
        raise SubstitutionError("Only pending requests can be reviewed.")
    leave.status = LeaveRequest.Status.APPROVED if approve else LeaveRequest.Status.REJECTED
    leave.reviewed_by, leave.reviewed_at, leave.review_note = user, timezone.now(), note
    leave.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note", "updated_at"])
    notify(faculty_users([leave.faculty_id]), kind=Notification.Kind.LEAVE,
           title=f"Leave {leave.start_date}–{leave.end_date} {leave.get_status_display().lower()}", body=note,
           payload={"leave": str(leave.id)})
    return leave


def faculty_load(faculty_id, institution_id, week_start: dt.date) -> dict:
    sessions = [s for s in effective_schedule(institution_id, week_start, week_start + dt.timedelta(days=6), faculty_id=faculty_id)
                if s["status"] not in ("CANCELLED", "MOVED_AWAY", "COVERED")]
    by_day = {}
    for s in sessions:
        by_day[s["date"]] = by_day.get(s["date"], 0) + s["period_count"]
    return {"week_start": week_start.isoformat(), "periods": sum(by_day.values()), "by_day": by_day,
            "substitutions": sum(1 for s in sessions if s["status"] == "SUBSTITUTED"),
            "minutes": sum(s["end_min"] - s["start_min"] for s in sessions)}

