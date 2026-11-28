"""Draft editing: atomic changesets validated by the shared validator, drop-target analysis and free rooms.

Invariant: an edit is rejected if it introduces any new HARD violation. Pre-existing violations (e.g. caused by
master data changed after generation) are reported but never block edits that fix or ignore them.
"""

from __future__ import annotations

import copy
import uuid

from django.db import transaction

from timetable_core.candidates import room_fits, slot_blocks
from timetable_core.domain import HARD, SOFT, Session
from timetable_core.timegrid import overlaps
from timetable_core.validator import validate

from . import adapters
from .models import EntryFaculty, TimetableChange, TimetableEntry, TimetableVersion


class EditError(Exception):
    def __init__(self, detail, status=400, report=None):
        super().__init__(detail)
        self.detail, self.status, self.report = detail, status, report


def _key(v):
    return (v.code, tuple(sorted(v.session_ids)))


def _block(problem, req, day, start):
    for b in slot_blocks(problem, req):
        if b.day == day and b.start == start:
            return b
    raise EditError(f"{req.name} cannot start there: it needs {req.periods_per_session} consecutive period(s) "
                    "of its batch's shift without a break.")


def _siblings(sessions: dict, s: Session) -> list[Session]:
    """Parallel options of the same elective move together."""
    if not s.elective_group_id:
        return []
    return [x for x in sessions.values() if x.id != s.id and x.elective_group_id == s.elective_group_id
            and (x.day, x.start, x.end) == (s.day, s.start, s.end)]


def _place(s: Session, b):
    s.day, s.start, s.end, s.first_period, s.period_count = b.day, b.start, b.end, b.first_period, b.period_count


def apply_ops(problem, sessions: dict[str, Session], ops: list[dict]) -> tuple[set, set, set]:
    changed, added, removed = set(), set(), set()

    def get(entry_id) -> Session:
        s = sessions.get(str(entry_id))
        if s is None:
            raise EditError(f"Class {entry_id} is not part of this version.")
        return s

    def movable(s):
        if s.locked:
            raise EditError(f"{problem.requirements[s.requirement_id].name} is locked. Unlock it first.")

    def room_ok(room_id):
        if room_id is not None and str(room_id) not in problem.rooms:
            raise EditError("Unknown or inactive room.")
        return str(room_id) if room_id else None

    for op in ops:
        kind = op.get("op")
        if kind == "move":
            s = get(op["entry"])
            movable(s)
            group = [s] + _siblings(sessions, s)
            for x in group:
                movable(x)
                _place(x, _block(problem, problem.requirements[x.requirement_id], int(op["weekday"]), int(op["start_min"])))
                changed.add(x.id)
            if "room" in op:
                s.room_id = room_ok(op["room"])
        elif kind == "swap":
            a, b = get(op["a"]), get(op["b"])
            if a.id == b.id:
                raise EditError("Choose two different classes to swap.")
            for x in (a, b):
                movable(x)
                if x.elective_group_id:
                    raise EditError("Elective classes move as a group; use move instead of swap.")
            ra, rb = problem.requirements[a.requirement_id], problem.requirements[b.requirement_id]
            ba, bb = _block(problem, ra, b.day, b.start), _block(problem, rb, a.day, a.start)
            _place(a, ba)
            _place(b, bb)
            changed |= {a.id, b.id}
        elif kind == "room":
            s = get(op["entry"])
            s.room_id = room_ok(op.get("room"))
            changed.add(s.id)
        elif kind == "lock":
            s = get(op["entry"])
            for x in [s] + _siblings(sessions, s):
                x.locked = bool(op.get("locked", True))
                changed.add(x.id)
        elif kind == "faculty":
            s = get(op["entry"])
            ids = tuple(sorted({str(f) for f in op.get("faculty") or []}))
            if not ids or any(f not in problem.faculty for f in ids):
                raise EditError("Choose at least one active faculty member.")
            s.faculty_ids = ids
            changed.add(s.id)
        elif kind == "add":
            req = problem.requirements.get(str(op.get("assignment")))
            if req is None:
                raise EditError("Unknown or inactive assignment.")
            b = _block(problem, req, int(op["weekday"]), int(op["start_min"]))
            sid = f"new:{uuid.uuid4()}"
            sessions[sid] = Session(sid, req.id, b.day, b.start, b.end, room_ok(op.get("room")), req.faculty_ids,
                                    req.group_ids, req.elective_group_id, False, b.first_period, b.period_count)
            added.add(sid)
        elif kind == "remove":
            s = get(op["entry"])
            movable(s)
            del sessions[s.id]
            removed.add(s.id)
            changed.discard(s.id)
        else:
            raise EditError(f"Unknown operation '{kind}'.")
    return changed - added, added, removed


def load(version: TimetableVersion):
    entries = list(adapters.version_entries(version))
    problem, sessions = adapters.problem_for_version(version, entries)
    return problem, {s.id: s for s in sessions}, {str(e.id): e for e in entries}


def apply_changeset(version: TimetableVersion, ops: list[dict], *, base_revision: int, user=None, dry_run=False) -> dict:
    if not ops:
        raise EditError("No changes were submitted.")
    with transaction.atomic():
        version = TimetableVersion.objects.select_for_update().get(pk=version.pk)
        if version.status != TimetableVersion.Status.DRAFT:
            raise EditError("Only draft versions can be edited. Clone this version to make changes.", 409)
        if base_revision != version.revision:
            raise EditError("This draft was changed by someone else. Reload and try again.", 409)
        problem, sessions, entries = load(version)
        baseline = {_key(v) for v in validate(problem, list(sessions.values())).hard}
        working = copy.deepcopy(sessions)
        changed, added, removed = apply_ops(problem, working, ops)
        report = validate(problem, list(working.values()))
        new_hard = [v for v in report.hard if _key(v) not in baseline]
        result = {"report": report.to_dict(), "new_violations": [v.to_dict() for v in new_hard],
                  "revision": version.revision, "applied": not new_hard and not dry_run}
        if new_hard:
            raise EditError("The change would create clashes.", 422, result)
        if dry_run:
            return result
        _persist(version, problem, working, entries, changed, added, removed)
        version.revision += 1
        version.validation = report.to_dict()
        version.save(update_fields=["revision", "validation", "updated_at"])
        TimetableChange.objects.create(institution_id=version.institution_id, version=version, user=user,
                                       revision=version.revision, ops=ops)
        result["revision"] = version.revision
        return result


def _persist(version, problem, sessions, entries, changed, added, removed):
    if removed:
        TimetableEntry.objects.filter(version=version, id__in=removed).delete()
    for sid in changed:
        s, e = sessions[sid], entries[sid]
        e.weekday, e.start_min, e.end_min = s.day, s.start, s.end
        e.first_period, e.period_count = s.first_period, s.period_count or e.period_count
        e.room_id, e.is_locked = s.room_id, s.locked
    if changed:
        TimetableEntry.objects.bulk_update([entries[sid] for sid in changed],
                                           ["weekday", "start_min", "end_min", "first_period", "period_count", "room",
                                            "is_locked"])
        EntryFaculty.objects.filter(entry_id__in=changed).delete()
        EntryFaculty.objects.bulk_create([
            EntryFaculty(institution_id=version.institution_id, entry_id=sid, faculty_id=f, version=version,
                         weekday=sessions[sid].day, start_min=sessions[sid].start, end_min=sessions[sid].end)
            for sid in changed for f in sessions[sid].faculty_ids])
    if added:
        adapters.write_sessions(version, [sessions[sid] for sid in added], problem)


def free_rooms(problem, sessions: list[Session], day: int, start: int, end: int, req=None, exclude=()) -> list[dict]:
    busy = {s.room_id for s in sessions if s.id not in exclude and s.day == day and overlaps(s.start, s.end, start, end)}
    rooms = [r for r in problem.rooms.values() if r.id not in busy and (req is None or room_fits(problem, req, r))
             and not any(iv.day == day and overlaps(start, end, iv.start, iv.end) for iv in r.unavailable)]
    return [{"id": r.id, "code": r.name, "capacity": r.capacity, "room_type": r.room_type}
            for r in sorted(rooms, key=lambda r: (r.capacity, r.name))]


def drop_targets(version: TimetableVersion, entry_id: str) -> dict:
    problem, sessions, _ = load(version)
    s = sessions.get(str(entry_id))
    if s is None:
        raise EditError("Class not found in this version.", 404)
    req = problem.requirements[s.requirement_id]
    moving = [s] + _siblings(sessions, s)
    moving_ids = {x.id for x in moving}
    fac = {f for x in moving for f in x.faculty_ids}
    rooms = {x.room_id for x in moving if x.room_id}
    leaves = problem.audience_leaves(tuple(g for x in moving for g in x.group_ids))
    others = [x for x in sessions.values() if x.id not in moving_ids]
    leaf_cache = {}

    def related(x):
        if x.group_ids not in leaf_cache:
            leaf_cache[x.group_ids] = problem.audience_leaves(x.group_ids)
        return set(x.faculty_ids) & fac or x.room_id in rooms or leaf_cache[x.group_ids] & leaves

    by_day = {}
    for x in others:
        if related(x):
            by_day.setdefault(x.day, []).append(x)
    targets = []
    for b in slot_blocks(problem, req):
        moved = []
        for x in moving:
            y = copy.copy(x)
            y.day, y.start, y.end = b.day, b.start, b.end
            moved.append(y)
        rep = validate(problem, moved + by_day.get(b.day, []), completeness=False)
        issues = [v for v in rep.violations if set(v.session_ids) & moving_ids]
        hard = [v for v in issues if v.severity == HARD]
        warnings = [v.message for v in issues if v.severity == SOFT]
        for f in s.faculty_ids:
            if any(iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in problem.faculty[f].avoid):
                warnings.append(f"{problem.faculty[f].name} prefers not to teach at this time.")
        occupants = sorted({i for v in hard if v.code == "BATCH_CLASH" for i in v.session_ids} - moving_ids)
        status, suggested = "ok" if not warnings else "warning", None
        if hard:
            status = "blocked"
            if all(v.code in ("ROOM_CLASH", "ROOM_UNAVAILABLE") for v in hard):
                alternatives = free_rooms(problem, list(sessions.values()), b.day, b.start, b.end, req, exclude=moving_ids)
                if alternatives:
                    status, suggested = "room", alternatives[0]
        targets.append({"weekday": b.day, "start_min": b.start, "end_min": b.end, "first_period": b.first_period,
                        "status": status, "reasons": [v.message for v in hard] + warnings,
                        "suggested_room": suggested, "occupants": occupants,
                        "current": (b.day, b.start) == (s.day, s.start)})
    return {"entry": s.id, "locked": s.locked, "targets": targets}


def diff(a: TimetableVersion, b: TimetableVersion) -> dict:
    """Changes from version a to version b, matched per assignment by time slot."""
    def slots(v):
        out = {}
        for e in v.entries.select_related("room").prefetch_related("faculty_links__faculty"):
            key = (e.weekday, e.start_min, e.end_min, e.room.code if e.room else None,
                   ", ".join(sorted(x.faculty.full_name for x in e.faculty_links.all())))
            out.setdefault((str(e.assignment_id), e.label), []).append(key)
        return out

    sa, sb = slots(a), slots(b)
    changes = []
    for key in sorted(set(sa) | set(sb), key=lambda k: k[1]):
        old, new = list(sa.get(key, [])), list(sb.get(key, []))
        for x in list(old):
            if x in new:
                old.remove(x)
                new.remove(x)
        for o, n in zip(sorted(old), sorted(new)):
            changes.append({"label": key[1], "type": "changed", "before": o, "after": n})
        for o in sorted(old)[len(new):]:
            changes.append({"label": key[1], "type": "removed", "before": o, "after": None})
        for n in sorted(new)[len(old):]:
            changes.append({"label": key[1], "type": "added", "before": None, "after": n})
    fields = ["weekday", "start_min", "end_min", "room", "faculty"]
    for c in changes:
        for side in ("before", "after"):
            if c[side]:
                c[side] = dict(zip(fields, c[side]))
    return {"from": str(a.id), "to": str(b.id), "changes": changes}
