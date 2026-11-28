"""The single shared timetable validator.

Used by: solver output verification, preflight (locked placements), the editor, publishing,
substitutions (date-specific schedules) and reports. It deliberately does not import any solver
code so that a modelling mistake in the solver is caught here instead of being repeated.

All clash detection is clock-minute interval overlap on the same weekday (or date), so shifts with
unaligned period timings are handled exactly.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .domain import HARD, INCOMPLETE, SOFT, Problem, Session
from .timegrid import blocks, label, overlaps, periods_for_day

CHAIN_GAP_MINUTES = 10  # sessions separated by <= this many minutes count as back-to-back


@dataclass(frozen=True)
class Violation:
    code: str
    severity: str
    message: str
    session_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["session_ids"] = list(self.session_ids)
        return d


@dataclass
class Report:
    violations: list[Violation] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def hard(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == HARD]

    @property
    def is_valid(self) -> bool:
        return not self.hard

    @property
    def is_publishable(self) -> bool:
        return not any(v.severity in (HARD, INCOMPLETE) for v in self.violations)

    def to_dict(self) -> dict:
        counts = defaultdict(int)
        for v in self.violations:
            counts[v.severity] += 1
        return {
            "is_valid": self.is_valid,
            "is_publishable": self.is_publishable,
            "counts": {HARD: counts[HARD], INCOMPLETE: counts[INCOMPLETE], SOFT: counts[SOFT]},
            "violations": [v.to_dict() for v in self.violations],
            "metrics": self.metrics,
        }


def _pairs(items: list[Session]):
    """Yield overlapping pairs from sessions of one resource on one day (sweep line)."""
    active: list[Session] = []
    for s in sorted(items, key=lambda x: (x.start, x.end, x.id)):
        active = [a for a in active if a.end > s.start]
        for a in active:
            yield a, s
        active.append(s)


def validate(problem: Problem, sessions: list[Session], *, completeness: bool = True) -> Report:
    report = Report()
    add = report.violations.append
    reqs, rooms, fac, groups = problem.requirements, problem.rooms, problem.faculty, problem.groups

    def name(s: Session) -> str:
        r = reqs.get(s.requirement_id)
        gnames = ", ".join(groups[g].name for g in s.group_ids if g in groups)
        return f"{r.name if r else s.requirement_id} [{gnames}] {label(s.day, s.start, s.end)}"

    valid: list[Session] = []
    for s in sessions:
        problems = []
        if s.start >= s.end:
            problems.append("has an empty or negative duration")
        if s.requirement_id not in reqs:
            problems.append("refers to an unknown assignment")
        if any(f not in fac for f in s.faculty_ids):
            problems.append("refers to an unknown faculty member")
        if not s.group_ids or any(g not in groups for g in s.group_ids):
            problems.append("refers to an unknown batch")
        if s.room_id is not None and s.room_id not in rooms:
            problems.append("refers to an unknown room")
        if problems:
            add(Violation("INVALID_SESSION", HARD, f"Session {s.id} " + "; ".join(problems) + ".", (s.id,)))
        else:
            valid.append(s)

    by_fac, by_room, by_leaf = defaultdict(list), defaultdict(list), defaultdict(list)
    leaves_cache: dict[tuple, frozenset] = {}
    for s in valid:
        for f in s.faculty_ids:
            by_fac[(f, s.day)].append(s)
        if s.room_id:
            by_room[(s.room_id, s.day)].append(s)
        key = tuple(sorted(s.group_ids))
        if key not in leaves_cache:
            leaves_cache[key] = problem.audience_leaves(key)
        for leaf in leaves_cache[key]:
            by_leaf[(leaf, s.day)].append(s)

    for (f, _), items in by_fac.items():
        for a, b in _pairs(items):
            add(Violation("FACULTY_CLASH", HARD, f"{fac[f].name} is double-booked: {name(a)} and {name(b)}.", (a.id, b.id)))
    for (r, _), items in by_room.items():
        for a, b in _pairs(items):
            add(Violation("ROOM_CLASH", HARD, f"Room {rooms[r].name} is double-booked: {name(a)} and {name(b)}.", (a.id, b.id)))
    seen_pairs = set()
    for (leaf, _), items in by_leaf.items():
        for a, b in _pairs(items):
            if a.elective_group_id and a.elective_group_id == b.elective_group_id:
                continue  # parallel options of the same elective
            pair = tuple(sorted((a.id, b.id)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            add(Violation("BATCH_CLASH", HARD,
                          f"{groups[leaf].name} has two classes at once: {name(a)} and {name(b)}.", pair))

    block_sets: dict[tuple[str, int], set] = {}
    per_req_day = defaultdict(int)
    fac_day_periods = defaultdict(int)
    fac_week_periods = defaultdict(int)
    for s in valid:
        r = reqs[s.requirement_id]
        if s.room_id is None:
            add(Violation("MISSING_ROOM", HARD, f"{name(s)} has no room.", (s.id,)))
        else:
            room = rooms[s.room_id]
            size = problem.audience_size(r)
            if size > room.capacity:
                add(Violation("ROOM_CAPACITY", HARD,
                              f"{name(s)}: {size} students exceed capacity {room.capacity} of {room.name}.", (s.id,)))
            if room.room_type != r.room_type:
                add(Violation("ROOM_TYPE", HARD,
                              f"{name(s)} needs a {r.room_type} room but {room.name} is {room.room_type}.", (s.id,)))
            for iv in room.unavailable:
                if iv.day == s.day and overlaps(s.start, s.end, iv.start, iv.end):
                    add(Violation("ROOM_UNAVAILABLE", HARD,
                                  f"Room {room.name} is unavailable {label(iv.day, iv.start, iv.end)} but hosts {name(s)}.",
                                  (s.id,)))
            missing = r.required_features - room.features
            if missing:
                add(Violation("ROOM_FEATURES", HARD,
                              f"{name(s)}: {room.name} lacks {', '.join(sorted(missing))}.", (s.id,)))
        for f in s.faculty_ids:
            for iv in fac[f].unavailable:
                if iv.day == s.day and overlaps(s.start, s.end, iv.start, iv.end):
                    add(Violation("FACULTY_UNAVAILABLE", HARD,
                                  f"{fac[f].name} is unavailable {label(iv.day, iv.start, iv.end)} but teaches {name(s)}.",
                                  (s.id,)))
            fac_day_periods[(f, s.day)] += r.periods_per_session
            fac_week_periods[f] += r.periods_per_session
        for g in s.group_ids:
            shift_id = groups[g].shift_id
            key = (shift_id, r.periods_per_session)
            if key not in block_sets:
                shift = problem.shifts.get(shift_id)
                block_sets[key] = {b.key for b in blocks(shift, r.periods_per_session)} if shift else set()
            if (s.day, s.start, s.end) not in block_sets[key]:
                what = f"{r.periods_per_session} consecutive periods without a break" if r.periods_per_session > 1 else "a period"
                add(Violation("INVALID_SLOT", HARD,
                              f"{name(s)} is not aligned to {what} of {groups[g].name}'s shift.", (s.id,)))
        per_req_day[(r.id, s.day)] += 1

    for (rid, _day), count in per_req_day.items():
        r = reqs[rid]
        if count > r.max_per_day:
            ids = tuple(s.id for s in valid if s.requirement_id == rid and s.day == _day)
            add(Violation("COURSE_DAILY_LIMIT", HARD,
                          f"{r.name} is scheduled {count} times on one day (limit {r.max_per_day}).", ids))
    for (f, _day), periods in fac_day_periods.items():
        limit = fac[f].max_periods_per_day
        if limit is not None and periods > limit:
            add(Violation("FACULTY_DAILY_LIMIT", HARD,
                          f"{fac[f].name} teaches {periods} periods on one day (limit {limit}).",
                          tuple(s.id for s in by_fac[(f, _day)])))
    for f, periods in fac_week_periods.items():
        limit = fac[f].max_periods_per_week
        if limit is not None and periods > limit:
            add(Violation("FACULTY_WEEKLY_LIMIT", HARD, f"{fac[f].name} teaches {periods} periods a week (limit {limit})."))

    by_req = defaultdict(list)
    for s in valid:
        by_req[s.requirement_id].append(s)
    for eid, elective in problem.electives.items():
        options = problem.elective_options(eid)
        slot_sets = {o.id: sorted((s.day, s.start, s.end) for s in by_req.get(o.id, [])) for o in options}
        if len({tuple(v) for v in slot_sets.values()}) > 1:
            add(Violation("ELECTIVE_SYNC", HARD,
                          f"Options of elective {elective.name} must run at exactly the same times.",
                          tuple(s.id for o in options for s in by_req.get(o.id, []))))

    if completeness:
        for r in reqs.values():
            n = len(by_req.get(r.id, []))
            if n != r.sessions_per_week:
                add(Violation("UNSCHEDULED" if n < r.sessions_per_week else "OVERSCHEDULED", INCOMPLETE,
                              f"{r.name}: {n} of {r.sessions_per_week} weekly sessions scheduled."))

    report.metrics = _metrics(problem, valid, by_fac, by_leaf, add)
    return report


def _metrics(problem: Problem, sessions, by_fac, by_leaf, add) -> dict:
    w = problem.weights
    fac = problem.faculty
    reqs = problem.requirements
    gaps = 0
    for (leaf, day), items in by_leaf.items():
        shift = problem.shifts.get(problem.groups[leaf].shift_id)
        if not shift:
            continue
        occupied = [p.index for p in periods_for_day(shift, day)
                    if any(overlaps(p.start, p.end, s.start, s.end) for s in items)]
        if occupied:
            gaps += (max(occupied) - min(occupied) + 1) - len(occupied)

    avoid_hits = preferred_hits = consecutive_excess = 0
    peak_sum = 0
    daily = defaultdict(int)
    for (f, day), items in by_fac.items():
        faculty = fac[f]
        for s in items:
            if any(iv.day == day and overlaps(s.start, s.end, iv.start, iv.end) for iv in faculty.avoid):
                avoid_hits += 1
            if any(iv.day == day and overlaps(s.start, s.end, iv.start, iv.end) for iv in faculty.preferred):
                preferred_hits += 1
            daily[(f, day)] += reqs[s.requirement_id].periods_per_session
        if faculty.max_consecutive:
            run, prev_end, run_ids = 0, None, []
            for s in sorted(items, key=lambda x: x.start) + [None]:
                if s is not None and prev_end is not None and s.start - prev_end <= CHAIN_GAP_MINUTES:
                    run += reqs[s.requirement_id].periods_per_session
                    run_ids.append(s.id)
                else:
                    if run > faculty.max_consecutive:
                        consecutive_excess += run - faculty.max_consecutive
                        add(Violation("CONSECUTIVE_LIMIT", SOFT,
                                      f"{faculty.name} teaches {run} periods back-to-back "
                                      f"(preferred max {faculty.max_consecutive}).", tuple(run_ids)))
                    if s is not None:
                        run, run_ids = reqs[s.requirement_id].periods_per_session, [s.id]
                if s is not None:
                    prev_end = s.end
    peaks = defaultdict(int)
    for (f, _day), v in daily.items():
        peaks[f] = max(peaks[f], v)
    peak_sum = sum(peaks.values())
    score = (w.student_gap * gaps + w.faculty_avoid * avoid_hits - w.faculty_preferred * preferred_hits
             + w.consecutive * consecutive_excess + w.faculty_daily_peak * peak_sum)
    return {
        "sessions": len(sessions),
        "student_gaps": gaps,
        "faculty_avoid_hits": avoid_hits,
        "faculty_preferred_hits": preferred_hits,
        "consecutive_excess": consecutive_excess,
        "faculty_daily_peak_sum": peak_sum,
        "score": score,
    }
