"""The effective timetable: what actually happens on a given date.

effective = published version active on the date (per timetable of the term containing the date)
          + academic calendar (holidays, "follows weekday" days)
          + active date-specific overrides (substitute / room change / move / cancel).

Every date-specific feature (portals, substitutions, free-room search, chatbot, ICS export) goes through
`effective_schedule`. It only reads, and accepts a database alias so the AI chatbot can run it on the
SELECT-only connection.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db.models import Q

from apps.academics.models import Batch, CalendarException, Term
from apps.timetables.models import Publication, Timetable, TimetableEntry

from .models import SessionOverride

MAX_RANGE_DAYS = 400


def dates(start: dt.date, end: dt.date):
    for i in range((end - start).days + 1):
        yield start + dt.timedelta(days=i)


def day_plan(institution_id, start: dt.date, end: dt.date, using="default") -> dict:
    """date -> {"term", "weekday", "versions": [version ids], "holiday": name|None}."""
    if (end - start).days > MAX_RANGE_DAYS:
        raise ValueError("Date range too long.")
    terms = list(Term.objects.using(using).filter(institution_id=institution_id, start_date__lte=end, end_date__gte=start))
    exceptions = {(c.term_id, c.date): c for c in CalendarException.objects.using(using).filter(
        institution_id=institution_id, date__range=(start, end))}
    timetables = defaultdict(list)
    for tt in Timetable.objects.using(using).filter(institution_id=institution_id, term__in=terms):
        timetables[tt.term_id].append(tt.id)
    pubs = defaultdict(list)
    for p in Publication.objects.using(using).filter(institution_id=institution_id, effective_from__lte=end,
                                                     timetable_id__in=[t for ts in timetables.values() for t in ts]):
        pubs[p.timetable_id].append(p)
    for items in pubs.values():
        items.sort(key=lambda p: (p.effective_from, p.created_at), reverse=True)
    plan = {}
    for d in dates(start, end):
        term = next((t for t in terms if t.start_date <= d <= t.end_date), None)
        if term is None:
            continue
        exc = exceptions.get((term.id, d))
        if exc and exc.kind == CalendarException.Kind.HOLIDAY:
            plan[d] = {"term": term, "weekday": None, "versions": [], "holiday": exc.name or "Holiday"}
            continue
        weekday = exc.follows_weekday if exc else d.isoweekday()
        versions = []
        for tt in timetables[term.id]:
            pub = next((p for p in pubs.get(tt, []) if p.effective_from <= d), None)
            if pub:
                versions.append(pub.version_id)
        plan[d] = {"term": term, "weekday": weekday, "versions": versions, "holiday": None}
    return plan


def related_batch_ids(batch_ids, using="default") -> set:
    ids = {str(b) for b in batch_ids}
    rows = Batch.objects.using(using).filter(Q(pk__in=ids) | Q(parent_id__in=ids)).values_list("pk", "parent_id")
    return ids | {str(pk) for pk, _ in rows} | {str(p) for _, p in rows if p}


def _entry_dict(e: TimetableEntry, d: dt.date, weekday: int) -> dict:
    fac = [{"id": str(x.faculty_id), "name": x.faculty.full_name} for x in e.faculty_links.all()]
    return {
        "key": f"{e.id}:{d.isoformat()}", "id": f"{e.id}:{d.isoformat()}", "entry": str(e.id), "date": d.isoformat(),
        "weekday": weekday, "start_min": e.start_min, "end_min": e.end_min, "assignment": str(e.assignment_id),
        "course": str(e.course_id), "course_code": e.course.code, "course_name": e.course.name, "kind": e.kind,
        "label": e.label, "elective_group": str(e.elective_group_id) if e.elective_group_id else None,
        "room": str(e.room_id) if e.room_id else None, "room_code": e.room.code if e.room_id else None,
        "batches": [{"id": str(x.batch_id), "name": x.batch.name} for x in e.batch_links.all()],
        "faculty": fac, "original_faculty": fac, "is_locked": False, "period_count": e.period_count,
        "shift": str(e.shift_id), "version": str(e.version_id), "status": None, "override": None, "note": "",
    }


def _apply(s: dict, ov: SessionOverride) -> dict:
    s = dict(s)
    s["override"] = str(ov.id)
    if ov.substitute_faculty_id:
        s["faculty"] = [{"id": str(ov.substitute_faculty_id), "name": ov.substitute_faculty.full_name}]
    if ov.new_room_id:
        s["room"], s["room_code"] = str(ov.new_room_id), ov.new_room.code
    s["status"] = {"SUBSTITUTE": "SUBSTITUTED", "ROOM_CHANGE": "ROOM_CHANGED", "MOVE": "MOVED", "CANCEL": "CANCELLED"}[ov.kind]
    s["note"] = ov.reason
    return s


def effective_schedule(institution_id, start: dt.date, end: dt.date, *, batch_ids=None, faculty_id=None, room_id=None,
                       entry_id=None, include_cancelled=True, using="default", exclude_override=None) -> list[dict]:
    plan = day_plan(institution_id, start, end, using)
    version_ids = {v for p in plan.values() for v in p["versions"]}
    overrides = list(SessionOverride.objects.using(using).filter(
        Q(date__range=(start, end)) | Q(new_date__range=(start, end)), institution_id=institution_id,
        status=SessionOverride.Status.ACTIVE).select_related("substitute_faculty", "new_room", "entry"))
    if exclude_override:
        overrides = [o for o in overrides if str(o.id) != str(exclude_override)]
    by_key = {(o.entry_id, o.date): o for o in overrides}
    moved_in = [o for o in overrides if o.kind == SessionOverride.Kind.MOVE and o.new_date and start <= o.new_date <= end]
    version_ids |= {o.entry.version_id for o in moved_in}

    qs = (TimetableEntry.objects.using(using).filter(version_id__in=version_ids)
          .select_related("course", "room").prefetch_related("faculty_links__faculty", "batch_links__batch"))
    if entry_id:
        qs = qs.filter(pk=entry_id)
    by_version = defaultdict(lambda: defaultdict(list))
    entries = {}
    for e in qs:
        by_version[e.version_id][e.weekday].append(e)
        entries[e.id] = e

    out = []
    for d, p in sorted(plan.items()):
        for vid in p["versions"]:
            for e in by_version[vid][p["weekday"]]:
                s = _entry_dict(e, d, p["weekday"])
                ov = by_key.get((e.id, d))
                if ov:
                    s = _apply(s, ov)
                    if ov.kind == SessionOverride.Kind.MOVE:
                        s["note"] = f"Moved to {ov.new_date} {ov.new_start_min // 60:02d}:{ov.new_start_min % 60:02d}. {ov.reason}".strip()
                        s["status"] = "MOVED_AWAY"
                    if s["status"] in ("CANCELLED", "MOVED_AWAY") and not include_cancelled:
                        continue
                out.append(s)
    for ov in moved_in:
        e = entries.get(ov.entry_id)
        if e is None:
            continue
        p = plan.get(ov.new_date)
        s = _apply(_entry_dict(e, ov.new_date, p["weekday"] if p and p["weekday"] else ov.new_date.isoweekday()), ov)
        s["start_min"], s["end_min"] = ov.new_start_min, ov.new_end_min
        s["key"] = s["id"] = f"{e.id}:{ov.new_date.isoformat()}:moved"
        s["note"] = f"Moved from {ov.date}. {ov.reason}".strip()
        out.append(s)

    if batch_ids:
        wanted = related_batch_ids(batch_ids, using)
        out = [s for s in out if any(b["id"] in wanted for b in s["batches"])]
    if faculty_id:
        fid = str(faculty_id)
        out = [s for s in out if any(f["id"] == fid for f in s["faculty"] + s["original_faculty"])]
        for s in out:  # the absent teacher sees their class as covered by someone else
            if s["status"] == "SUBSTITUTED" and not any(f["id"] == fid for f in s["faculty"]):
                s["status"] = "COVERED"
    if room_id:
        out = [s for s in out if s["room"] == str(room_id)]
    out.sort(key=lambda s: (s["date"], s["start_min"], s["course_code"]))
    return out


def holidays(institution_id, start, end, using="default") -> list[dict]:
    return [{"date": d.isoformat(), "name": p["holiday"]} for d, p in sorted(day_plan(institution_id, start, end, using).items())
            if p["holiday"]]
