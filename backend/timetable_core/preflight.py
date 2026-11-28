"""Preflight: fast, explainable checks that tell administrators why a timetable cannot be generated."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .candidates import available_blocks, room_candidates, room_fits, slot_blocks, union_minutes
from .domain import Problem, Session
from .timegrid import label, overlaps, periods_for_day, shift_errors
from .validator import validate

ERROR, WARNING = "ERROR", "WARNING"


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    message: str
    hint: str = ""
    refs: tuple[str, ...] = ()

    def to_dict(self):
        d = asdict(self)
        d["refs"] = list(self.refs)
        return d


@dataclass
class PreflightReport:
    issues: list[Issue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not any(i.severity == ERROR for i in self.issues)

    def to_dict(self):
        return {"ok": self.ok, "issues": [i.to_dict() for i in self.issues], "stats": self.stats}


def lock_sessions(problem: Problem) -> list[Session]:
    out = []
    for i, lk in enumerate(problem.locks):
        r = problem.requirements.get(lk.requirement_id)
        if r:
            out.append(Session(f"lock-{i}", r.id, lk.day, lk.start, lk.end, lk.room_id, r.faculty_ids, r.group_ids,
                               r.elective_group_id, locked=True))
    return out


def preflight(problem: Problem) -> PreflightReport:
    rep = PreflightReport()
    err = lambda code, msg, hint="", refs=(): rep.issues.append(Issue(code, ERROR, msg, hint, tuple(refs)))  # noqa: E731
    warn = lambda code, msg, hint="", refs=(): rep.issues.append(Issue(code, WARNING, msg, hint, tuple(refs)))  # noqa: E731

    for s in problem.shifts.values():
        for e in shift_errors(s):
            err("SHIFT_INVALID", f"Shift {s.name}: {e}", "Fix the shift configuration.", [s.id])
    if not rep.ok:
        return rep
    for g in problem.groups.values():
        if g.shift_id not in problem.shifts:
            err("GROUP_NO_SHIFT", f"Batch {g.name} has no valid shift.", "Assign a shift to the batch.", [g.id])
    if not problem.requirements:
        err("NO_ASSIGNMENTS", "There are no teaching assignments to schedule.", "Create course assignments first.")
    if not problem.rooms:
        err("NO_ROOMS", "No rooms are defined.", "Add classrooms and laboratories.")

    avail = {}
    total_sessions = total_periods = 0
    for r in problem.requirements.values():
        total_sessions += r.sessions_per_week
        total_periods += r.sessions_per_week * r.periods_per_session
        refs = [r.id]
        if not r.faculty_ids:
            err("NO_FACULTY", f"{r.name} has no faculty assigned.", "Assign at least one faculty member.", refs)
        if not r.group_ids:
            err("NO_BATCH", f"{r.name} has no batch.", "Assign the batch(es) attending.", refs)
        unknown = [f for f in r.faculty_ids if f not in problem.faculty] + [g for g in r.group_ids if g not in problem.groups]
        if unknown:
            err("UNKNOWN_REFERENCE", f"{r.name} refers to inactive or missing records.", "Re-save the assignment.", refs)
            continue
        if r.sessions_per_week < 1 or r.periods_per_session < 1:
            err("INVALID_LOAD", f"{r.name} must have at least one session of one period.", "", refs)
            continue
        base = slot_blocks(problem, r)
        if not base:
            shifts = {problem.groups[g].shift_id for g in r.group_ids}
            if len(shifts) > 1:
                err("NO_COMMON_SLOT", f"{r.name}: the batches attend different shifts with no common "
                    f"{r.periods_per_session}-period slot.", "Combine only batches whose shift timings coincide.", refs)
            else:
                err("BLOCK_DOES_NOT_FIT", f"{r.name} needs {r.periods_per_session} consecutive periods without a break, "
                    "which the shift does not have.", "Shorten the block or move the break.", refs)
            continue
        blocks_ok = available_blocks(problem, r)
        avail[r.id] = blocks_ok
        if not blocks_ok:
            err("FACULTY_NEVER_AVAILABLE", f"{r.name}: the assigned faculty are unavailable at every possible time.",
                "Relax faculty unavailability or assign other faculty.", refs + list(r.faculty_ids))
            continue
        days = len({b.day for b in blocks_ok})
        if days * r.max_per_day < r.sessions_per_week:
            err("NOT_ENOUGH_DAYS", f"{r.name} needs {r.sessions_per_week} sessions but can be placed on only {days} "
                f"day(s) at {r.max_per_day} per day.", "Increase the per-day limit or faculty availability.", refs)
        rooms_for = room_candidates(problem, r)
        if len(rooms_for) == 1 and rooms_for[0].unavailable:
            only = rooms_for[0]
            open_days = len({b.day for b in blocks_ok if not any(
                iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in only.unavailable)})
            if open_days * r.max_per_day < r.sessions_per_week:
                err("ROOM_UNAVAILABLE_FIXED", f"{r.name} must use room {only.name}, which is unavailable at too many "
                    "of the possible times.", "Free up the room, or allow another room for this class.", refs + [only.id])
        if not rooms_for:
            reason = []
            if r.fixed_room_id:
                room = problem.rooms.get(r.fixed_room_id)
                reason.append(f"fixed room {room.name if room else '?'} is unsuitable")
            else:
                size = problem.audience_size(r)
                if not any(x.room_type == r.room_type for x in problem.rooms.values()):
                    reason.append(f"no {r.room_type} rooms exist")
                elif not any(x.room_type == r.room_type and x.capacity >= size for x in problem.rooms.values()):
                    reason.append(f"no {r.room_type} room holds {size} students")
                else:
                    reason.append(f"no room has {', '.join(sorted(r.required_features))}")
            err("NO_SUITABLE_ROOM", f"{r.name}: {'; '.join(reason)}.", "Add a suitable room or change requirements.", refs)

    # Faculty load and capacity.
    fac_reqs = defaultdict(list)
    for r in problem.requirements.values():
        for f in r.faculty_ids:
            fac_reqs[f].append(r)
    for fid, reqs in fac_reqs.items():
        f = problem.faculty.get(fid)
        if not f:
            continue
        periods = sum(r.sessions_per_week * r.periods_per_session for r in reqs)
        minutes = sum(r.sessions_per_week * (avail[r.id][0].end - avail[r.id][0].start) for r in reqs if avail.get(r.id))
        supply = union_minutes(b.key for r in reqs for b in avail.get(r.id, []))
        if f.max_periods_per_week is not None and periods > f.max_periods_per_week:
            err("FACULTY_OVERLOAD", f"{f.name} is assigned {periods} periods/week but the limit is {f.max_periods_per_week}.",
                "Reassign some classes or raise the weekly limit.", [fid])
        if minutes > supply:
            err("FACULTY_NO_CAPACITY", f"{f.name} needs {minutes} teaching minutes/week but is available for only "
                f"{supply} minutes in the relevant shifts.", "Reduce unavailability or reassign classes.", [fid])
        if f.max_periods_per_day is not None:
            days = len({b.day for r in reqs for b in avail.get(r.id, [])})
            if f.max_periods_per_day * days < periods:
                err("FACULTY_DAILY_CAPACITY", f"{f.name} needs {periods} periods but {days} day(s) × "
                    f"{f.max_periods_per_day} periods/day is not enough.", "Raise the daily limit.", [fid])

    # Batch load: every leaf group's demand must fit its shift (parallel elective options count once).
    leaf_demand = defaultdict(int)
    counted_electives = set()
    for r in problem.requirements.values():
        if not avail.get(r.id):
            continue
        dur = avail[r.id][0].end - avail[r.id][0].start
        leaves = problem.audience_leaves(r.group_ids)
        if r.elective_group_id:
            for leaf in leaves:
                if (leaf, r.elective_group_id) in counted_electives:
                    continue
                counted_electives.add((leaf, r.elective_group_id))
                leaf_demand[leaf] += r.sessions_per_week * dur
        else:
            for leaf in leaves:
                leaf_demand[leaf] += r.sessions_per_week * dur
    for leaf, demand in leaf_demand.items():
        g = problem.groups[leaf]
        shift = problem.shifts[g.shift_id]
        supply = sum(p.end - p.start for d in shift.working_days for p in periods_for_day(shift, d))
        if demand > supply:
            err("BATCH_OVERLOAD", f"{g.name} needs {demand} minutes of classes/week but its shift has only {supply}.",
                "Reduce weekly sessions or extend the shift.", [leaf])

    # Room pools (Hall-style check over the distinct compatible-room sets).
    pools = {}
    for r in problem.requirements.values():
        if avail.get(r.id):
            pools[r.id] = frozenset(x.id for x in room_candidates(problem, r))
    for pool in set(pools.values()):
        if not pool:
            continue
        members = [rid for rid, p in pools.items() if p and p <= pool]
        seen_e, demand = set(), 0
        for rid in members:
            r = problem.requirements[rid]
            demand += r.sessions_per_week * (avail[rid][0].end - avail[rid][0].start)
            seen_e.add(r.elective_group_id)
        supply = len(pool) * union_minutes(b.key for rid in members for b in avail[rid])
        if demand > supply:
            names = ", ".join(sorted(problem.rooms[x].name for x in pool))
            err("ROOM_POOL_OVERLOAD", f"Rooms {names} are needed for {demand} minutes/week but can offer only {supply}.",
                "Add rooms of this type or reduce demand.", sorted(pool))

    # Electives.
    for eid, e in problem.electives.items():
        options = problem.elective_options(eid)
        if not options:
            warn("ELECTIVE_EMPTY", f"Elective {e.name} has no options.", "", [eid])
            continue
        if len({(o.sessions_per_week, o.periods_per_session) for o in options}) > 1:
            err("ELECTIVE_MISMATCH", f"Options of elective {e.name} must have the same sessions per week and block length.",
                "Align the option loads.", [eid])
            continue
        fac_count = defaultdict(int)
        for o in options:
            for f in set(o.faculty_ids):
                fac_count[f] += 1
        shared = [problem.faculty[f].name for f, c in fac_count.items() if c > 1 and f in problem.faculty]
        if shared:
            err("ELECTIVE_FACULTY_SHARED", f"Elective {e.name}: {', '.join(shared)} teach(es) more than one parallel option.",
                "Each parallel option needs different faculty.", [eid])
        common = None
        for o in options:
            keys = {b.key for b in avail.get(o.id, [])}
            common = keys if common is None else common & keys
        if not common:
            err("ELECTIVE_NO_COMMON_SLOT", f"Options of elective {e.name} have no common time when all their faculty "
                "and batches are available.", "Check faculty availability and batch shifts.", [eid])
        rooms_any = set()
        for o in options:
            rooms_any |= {x.id for x in room_candidates(problem, o)}
        if len(rooms_any) < len(options):
            err("ELECTIVE_ROOMS", f"Elective {e.name} runs {len(options)} options in parallel but only "
                f"{len(rooms_any)} suitable rooms exist.", "Add rooms.", [eid])

    # Locked placements.
    lock_count = defaultdict(int)
    for lk in problem.locks:
        r = problem.requirements.get(lk.requirement_id)
        if not r:
            err("LOCK_UNKNOWN", "A locked class refers to an assignment that no longer exists.", "Unlock it.")
            continue
        lock_count[r.id] += 1
        where = label(lk.day, lk.start, lk.end)
        if (lk.day, lk.start, lk.end) not in {b.key for b in slot_blocks(problem, r)}:
            err("LOCK_INVALID_SLOT", f"Locked {r.name} at {where} no longer matches the shift periods.", "Unlock or move it.", [r.id])
        if lk.room_id and lk.room_id in problem.rooms and not room_fits(problem, r, problem.rooms[lk.room_id]):
            err("LOCK_ROOM_UNSUITABLE", f"Locked {r.name} at {where} uses an unsuitable room.", "Change its room.", [r.id])
    for rid, n in lock_count.items():
        r = problem.requirements[rid]
        if n > r.sessions_per_week:
            err("LOCK_TOO_MANY", f"{r.name} has {n} locked sessions but only {r.sessions_per_week} per week.", "", [rid])
    if problem.locks:
        # Elective synchronisation is enforced by the solver (locking one option fixes the whole slot), so only real
        # clashes between locked classes count here.
        for v in validate(problem, lock_sessions(problem), completeness=False).hard:
            if v.code not in ("MISSING_ROOM", "ELECTIVE_SYNC"):
                err("LOCK_CONFLICT", f"Locked classes conflict: {v.message}", "Unlock or move one of them.")
        for eid, e in problem.electives.items():
            option_ids = {o.id for o in problem.elective_options(eid)}
            times = {(lk.day, lk.start, lk.end) for lk in problem.locks if lk.requirement_id in option_ids}
            per_week = max((o.sessions_per_week for o in problem.elective_options(eid)), default=0)
            if len(times) > per_week:
                err("LOCK_ELECTIVE_TIMES", f"Options of elective {e.name} are locked at {len(times)} different times, "
                    f"but the elective meets only {per_week} time(s) a week.", "Lock its options at the same times.", [eid])

    rep.stats = {
        "assignments": len(problem.requirements),
        "sessions": total_sessions,
        "periods": total_periods,
        "faculty": len(problem.faculty),
        "rooms": len(problem.rooms),
        "batches": len(problem.groups),
        "locks": len(problem.locks),
    }
    return rep
