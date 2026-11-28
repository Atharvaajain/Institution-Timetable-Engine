"""CP-SAT timetable generator.

Pipeline: preflight -> build model -> solve -> decode -> verify with the shared validator.
A timetable is only returned when the independent validator finds zero hard violations.

Model summary
- x[u, i]: placement unit u (one weekly session, or one synchronised slot of an elective) starts at block i.
  Candidate blocks are pre-filtered (shift periods, lab-block contiguity, faculty unavailability, locks).
- Faculty and student groups: for every distinct start minute m of a day, at most one placement covering m.
  Pairwise-overlapping intervals share a common point, so this is exact for unaligned shifts.
- Rooms: optional fixed-size intervals per compatible room sharing the unit's start; NoOverlap per room.
"""

from __future__ import annotations

import os
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from .candidates import available_blocks, room_candidates, slot_blocks
from .domain import Problem, Requirement, Session
from .preflight import PreflightReport, preflight
from .timegrid import Block, label, overlaps, periods_for_day
from .validator import CHAIN_GAP_MINUTES, Report, validate

OPTIMAL, FEASIBLE, INFEASIBLE = "OPTIMAL", "FEASIBLE", "INFEASIBLE"
PREFLIGHT_FAILED, TIMEOUT, CANCELLED, VERIFICATION_FAILED = "PREFLIGHT_FAILED", "TIMEOUT", "CANCELLED", "VERIFICATION_FAILED"


@dataclass
class SolveOptions:
    time_limit_s: float = 60.0
    workers: int = min(8, os.cpu_count() or 1)
    seed: int = 0
    hints: list[Session] | None = None
    diagnose: bool = True
    use_home_rooms: bool = True


@dataclass
class SolveResult:
    status: str
    sessions: list[Session] = field(default_factory=list)
    report: Report | None = None
    preflight: PreflightReport | None = None
    diagnosis: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in (OPTIMAL, FEASIBLE)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "sessions": len(self.sessions),
            "report": self.report.to_dict() if self.report else None,
            "preflight": self.preflight.to_dict() if self.preflight else None,
            "diagnosis": self.diagnosis,
            "stats": self.stats,
        }


@dataclass
class _Unit:
    key: str
    group_key: str
    k: int
    members: list[Requirement]
    blocks: list[Block]
    lock_key: tuple | None = None
    locked_index: int | None = None  # used only in diagnosis mode
    room_locks: dict = field(default_factory=dict)
    faculty: frozenset = frozenset()
    leaves: frozenset = frozenset()

    @property
    def periods(self) -> int:
        return self.members[0].periods_per_session

    @property
    def max_per_day(self) -> int:
        return min(m.max_per_day for m in self.members)


def _units(problem: Problem, relax: bool) -> list[_Unit]:
    """relax=True keeps every slot (unavailability/locks become switchable constraints for diagnosis)."""
    locks = defaultdict(list)
    for lk in problem.locks:
        locks[lk.requirement_id].append(lk)
    pick = slot_blocks if relax else available_blocks
    units, done = [], set()
    for r in sorted(problem.requirements.values(), key=lambda x: x.id):
        eid = r.elective_group_id if r.elective_group_id in problem.electives else None
        if eid:
            if eid in done:
                continue
            done.add(eid)
            members = problem.elective_options(eid)
            common: dict | None = None
            for o in members:
                found = {b.key: b for b in pick(problem, o)}
                common = found if common is None else {k: v for k, v in common.items() if k in found}
            base = sorted(common.values(), key=lambda b: b.key)
            lock_keys = sorted({(lk.day, lk.start, lk.end) for o in members for lk in locks[o.id]})
            group_key, n = f"E:{eid}", members[0].sessions_per_week
        else:
            members, base = [r], pick(problem, r)
            lock_keys = [(lk.day, lk.start, lk.end) for lk in locks[r.id]]
            group_key, n = r.id, r.sessions_per_week
        all_slots = {b.key: b for o in members for b in slot_blocks(problem, o)}
        for k in range(n):
            lock_key = lock_keys[k] if k < len(lock_keys) else None
            room_locks = {lk.requirement_id: lk.room_id for o in members for lk in locks[o.id]
                          if lock_key and (lk.day, lk.start, lk.end) == lock_key and lk.room_id}
            blocks, locked_index = base, None
            if lock_key:
                if relax:
                    blocks = base if lock_key in {b.key for b in base} else base + [all_slots[lock_key]]
                    locked_index = [b.key for b in blocks].index(lock_key)
                else:
                    blocks = [all_slots[lock_key]]
            units.append(_Unit(
                key=f"{group_key}#{k}", group_key=group_key, k=k, members=members, blocks=list(blocks),
                lock_key=lock_key, locked_index=locked_index, room_locks=room_locks,
                faculty=frozenset(f for o in members for f in o.faculty_ids),
                leaves=problem.audience_leaves(tuple(g for o in members for g in o.group_ids)),
            ))
    return units


class _Model:
    def __init__(self, problem: Problem, units: list[_Unit], opts: SolveOptions, diagnose: bool = False):
        self.p, self.units, self.opts, self.diagnose = problem, units, opts, diagnose
        self.m = cp_model.CpModel()
        self.guards: dict[str, tuple] = {}
        self.x: list[list] = []
        self.rooms: dict[tuple, list] = {}
        self.terms: list = []
        self._build()

    def guard(self, key: str, desc: str):
        if not self.diagnose:
            return None
        if key not in self.guards:
            self.guards[key] = (self.m.new_bool_var(key), desc)
        return self.guards[key][0]

    def at_most(self, items, bound, lit):
        if lit is None and bound == 1:
            self.m.add_at_most_one(items)
        else:
            ct = self.m.add(sum(items) <= bound)
            if lit is not None:
                ct.only_enforce_if(lit)

    def _build(self):
        p, m, units = self.p, self.m, self.units
        for u in units:
            xs = [m.new_bool_var(f"x[{u.key},{i}]") for i in range(len(u.blocks))]
            m.add_exactly_one(xs)
            self.x.append(xs)
            if u.locked_index is not None:
                lit = self.guard(f"lock:{u.key}", f"Locked placement of {u.members[0].name} at {label(*u.lock_key)}")
                m.add(xs[u.locked_index] == 1).only_enforce_if(lit)
            if self.diagnose:
                for f in u.faculty:
                    fac = p.faculty[f]
                    lit = self.guard(f"avail:{f}", f"Unavailability of {fac.name}")
                    for i, b in enumerate(u.blocks):
                        if any(iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in fac.unavailable):
                            m.add(xs[i] == 0).only_enforce_if(lit)

        fac_units, leaf_units, by_group = defaultdict(list), defaultdict(list), defaultdict(list)
        for ui, u in enumerate(units):
            for f in u.faculty:
                fac_units[f].append(ui)
            for leaf in u.leaves:
                leaf_units[leaf].append(ui)
            by_group[u.group_key].append(ui)

        for f, uis in fac_units.items():
            fac = p.faculty[f]
            lit = self.guard(f"fac:{f}", f"{fac.name} cannot teach two classes at once"
                             + (f" or more than {fac.max_periods_per_day} periods a day" if fac.max_periods_per_day else ""))
            self._no_overlap(uis, lit)
            if fac.max_periods_per_day is not None:
                for _day, items in self._by_day(uis).items():
                    if sum(units[ui].periods for ui in {ui for ui, _, _ in items}) > fac.max_periods_per_day:
                        terms = [units[ui].periods * self.x[ui][i] for ui, i, _ in items]
                        self.at_most(terms, fac.max_periods_per_day, lit)
        for leaf, uis in leaf_units.items():
            lit = self.guard(f"group:{leaf}", f"{p.groups[leaf].name} cannot attend two classes at once")
            self._no_overlap(uis, lit)
        for gk, uis in by_group.items():
            u0 = units[uis[0]]
            if len(uis) > u0.max_per_day:
                lit = self.guard(f"daily:{gk}", f"{u0.members[0].name}: at most {u0.max_per_day} session(s) per day")
                for _day, items in self._by_day(uis).items():
                    self.at_most([self.x[ui][i] for ui, i, _ in items], u0.max_per_day, lit)
            if not self.diagnose:  # symmetry breaking between interchangeable sessions
                free = [ui for ui in uis if units[ui].lock_key is None]
                for a, b in zip(free, free[1:]):
                    m.add(sum(i * v for i, v in enumerate(self.x[a])) < sum(i * v for i, v in enumerate(self.x[b])))

        self._rooms()
        if not self.diagnose:
            self._objective(fac_units, leaf_units)
            self._hints()

    def _by_day(self, uis):
        out = defaultdict(list)
        for ui in uis:
            for i, b in enumerate(self.units[ui].blocks):
                out[b.day].append((ui, i, b))
        return out

    def _no_overlap(self, uis, lit):
        for _day, items in self._by_day(uis).items():
            for t in sorted({b.start for _, _, b in items}):
                cover = [(ui, self.x[ui][i]) for ui, i, b in items if b.start <= t < b.end]
                if len({ui for ui, _ in cover}) > 1:
                    self.at_most([v for _, v in cover], 1, lit)

    def _rooms(self):
        m, intervals = self.m, defaultdict(list)
        for ui, u in enumerate(self.units):
            xs = self.x[ui]
            starts = [b.day * 1440 + b.start for b in u.blocks]
            durs = [b.end - b.start for b in u.blocks]
            start = m.new_int_var_from_domain(cp_model.Domain.from_values(sorted(set(starts))), f"S[{u.key}]")
            m.add(start == sum(s * v for s, v in zip(starts, xs)))
            fixed = len(set(durs)) == 1
            size = durs[0] if fixed else sum(d * v for d, v in zip(durs, xs))
            for r in u.members:
                if r.id in u.room_locks and u.room_locks[r.id] in self.p.rooms:
                    cands = [self.p.rooms[u.room_locks[r.id]]]
                else:
                    cands = room_candidates(self.p, r, use_home_rooms=self.opts.use_home_rooms)
                choice = []
                for room in cands:
                    y = None if len(cands) == 1 else m.new_bool_var(f"y[{u.key},{r.id},{room.id}]")
                    if fixed:
                        iv = (m.new_fixed_size_interval_var(start, size, f"iv[{u.key},{room.id}]") if y is None
                              else m.new_optional_fixed_size_interval_var(start, size, y, f"iv[{u.key},{room.id}]"))
                    else:
                        iv = (m.new_interval_var(start, size, start + size, f"iv[{u.key},{room.id}]") if y is None
                              else m.new_optional_interval_var(start, size, start + size, y, f"iv[{u.key},{room.id}]"))
                    intervals[room.id].append(iv)
                    choice.append((room.id, y))
                if len(choice) > 1:
                    m.add_exactly_one([y for _, y in choice])
                self.rooms[(ui, r.id)] = choice
        for room_id, ivs in intervals.items():
            for iv in self.p.rooms[room_id].unavailable:  # room closed: a fixed block nobody may overlap
                ivs.append(m.new_fixed_size_interval_var(iv.day * 1440 + iv.start, iv.end - iv.start, f"closed[{room_id}]"))
            if len(ivs) > 1:
                m.add_no_overlap(ivs)

    def _objective(self, fac_units, leaf_units):
        p, m, units, w, terms = self.p, self.m, self.units, self.p.weights, self.terms
        for ui, u in enumerate(units):
            for i, b in enumerate(u.blocks):
                cost = 0
                for f in u.faculty:
                    fac = p.faculty[f]
                    if any(iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in fac.avoid):
                        cost += w.faculty_avoid
                    if any(iv.day == b.day and overlaps(b.start, b.end, iv.start, iv.end) for iv in fac.preferred):
                        cost -= w.faculty_preferred
                if cost:
                    terms.append(cost * self.x[ui][i])

        if w.student_gap:
            for leaf, uis in leaf_units.items():
                if len(uis) < 2:
                    continue
                shift = p.shifts[p.groups[leaf].shift_id]
                by_day = self._by_day(uis)
                for day, items in by_day.items():
                    periods = periods_for_day(shift, day)
                    n = len(periods)
                    if n < 3:
                        continue
                    occ = [sum(self.x[ui][i] for ui, i, b in items if b.start <= q.start and q.end <= b.end) for q in periods]
                    before, after = [None] * n, [None] * n
                    for j in range(1, n):
                        before[j] = m.new_bool_var("")
                        m.add(before[j] >= occ[j - 1])
                        if j > 1:
                            m.add(before[j] >= before[j - 1])
                    for j in range(n - 2, -1, -1):
                        after[j] = m.new_bool_var("")
                        m.add(after[j] >= occ[j + 1])
                        if j < n - 2:
                            m.add(after[j] >= after[j + 1])
                    for j in range(1, n - 1):
                        gap = m.new_bool_var("")
                        m.add(gap >= before[j] + after[j] - occ[j] - 1)
                        terms.append(w.student_gap * gap)

        for f, uis in fac_units.items():
            fac = p.faculty[f]
            by_day = self._by_day(uis)
            total = sum(units[ui].periods for ui in uis)
            if w.faculty_daily_peak and len(by_day) > 1:
                peak = m.new_int_var(0, total, f"peak[{f}]")
                for items in by_day.values():
                    m.add(peak >= sum(units[ui].periods * self.x[ui][i] for ui, i, _ in items))
                terms.append(w.faculty_daily_peak * peak)
            k = fac.max_consecutive
            if not (k and w.consecutive and total > k):
                continue
            shift_ids = {p.groups[g].shift_id for ui in uis for r in units[ui].members if f in r.faculty_ids
                         for g in r.group_ids}
            for sid in shift_ids:
                shift = p.shifts[sid]
                for day, items in by_day.items():
                    periods = periods_for_day(shift, day)
                    for j in range(len(periods) - k):
                        window = periods[j : j + k + 1]
                        if any(window[t + 1].start - window[t].end > CHAIN_GAP_MINUTES for t in range(k)):
                            continue
                        busy = [self.x[ui][i] for q in window for ui, i, b in items if overlaps(b.start, b.end, q.start, q.end)]
                        if len(busy) <= k:
                            continue
                        excess = m.new_int_var(0, k + 1, "")
                        m.add(excess >= sum(busy) - k)
                        terms.append(w.consecutive * excess)
        if terms:
            m.minimize(sum(terms))

    def _hints(self):
        if not self.opts.hints:
            return
        wanted = defaultdict(list)
        for s in self.opts.hints:
            wanted[s.requirement_id].append((s.day, s.start, s.end))
        used = defaultdict(set)
        for ui, u in enumerate(self.units):
            if u.lock_key:
                continue
            keys = [b.key for b in u.blocks]
            for key in wanted.get(u.members[0].id, []):
                if key in keys and key not in used[u.group_key]:
                    used[u.group_key].add(key)
                    idx = keys.index(key)
                    for i, v in enumerate(self.x[ui]):
                        self.m.add_hint(v, i == idx)
                    break


class _Callback(cp_model.CpSolverSolutionCallback):
    def __init__(self, progress):
        super().__init__()
        self.progress, self.solutions = progress, 0

    def on_solution_callback(self):
        self.solutions += 1
        if self.progress:
            self.progress({"solutions": self.solutions, "objective": self.objective_value,
                           "bound": self.best_objective_bound, "wall_time": round(self.wall_time, 2)})


def _decode(model: _Model, solver: cp_model.CpSolver) -> list[Session]:
    sessions = []
    for ui, u in enumerate(model.units):
        i = next(i for i, v in enumerate(model.x[ui]) if solver.boolean_value(v))
        b = u.blocks[i]
        for r in u.members:
            choice = model.rooms[(ui, r.id)]
            room_id = next((rid for rid, y in choice if y is None or solver.boolean_value(y)), None)
            sessions.append(Session(
                id=f"{r.id}#{u.k}", requirement_id=r.id, day=b.day, start=b.start, end=b.end, room_id=room_id,
                faculty_ids=r.faculty_ids, group_ids=r.group_ids, elective_group_id=r.elective_group_id,
                locked=bool(u.lock_key and r.id in {lk.requirement_id for lk in model.p.locks
                                                    if (lk.day, lk.start, lk.end) == u.lock_key}),
                first_period=b.first_period, period_count=b.period_count,
            ))
    return sessions


def diagnose(problem: Problem, time_limit_s: float = 30.0) -> list[str]:
    """Find a small set of requirements that cannot all hold together (assumption-based core)."""
    model = _Model(problem, _units(problem, relax=True), SolveOptions(), diagnose=True)
    model.m.add_assumptions([lit for lit, _ in model.guards.values()])
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_workers = 1
    status = solver.solve(model.m)
    if status != cp_model.INFEASIBLE:
        return ["The solver could not prove which requirements conflict within the time limit."]
    by_index = {lit.index: desc for lit, desc in model.guards.values()}
    core = [by_index[i] for i in solver.sufficient_assumptions_for_infeasibility() if i in by_index]
    if not core:
        return ["Room availability is insufficient: suitable rooms cannot host all classes at the required times."]
    return ["These requirements cannot all be satisfied together:"] + sorted(set(core))


def solve(problem: Problem, options: SolveOptions | None = None, progress: Callable[[dict], None] | None = None,
          should_stop: Callable[[], bool] | None = None) -> SolveResult:
    opts = options or SolveOptions()
    pre = preflight(problem)
    if not pre.ok:
        return SolveResult(PREFLIGHT_FAILED, preflight=pre)
    model = _Model(problem, _units(problem, relax=False), opts)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = opts.time_limit_s
    solver.parameters.num_workers = max(1, opts.workers)
    solver.parameters.random_seed = opts.seed

    cancelled, done = [False], threading.Event()

    def watch():
        while not done.wait(1.0):
            if should_stop and should_stop():
                cancelled[0] = True
                solver.stop_search()
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        cb = _Callback(progress)
        status = solver.solve(model.m, cb)
    finally:
        done.set()
        watcher.join(timeout=5)

    stats = {"units": len(model.units), "variables": len(model.m.proto.variables),
             "constraints": len(model.m.proto.constraints), "wall_time": round(solver.wall_time, 2),
             "solutions": cb.solutions}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        stats.update(objective=solver.objective_value, bound=solver.best_objective_bound)
        sessions = _decode(model, solver)
        report = validate(problem, sessions)
        if not report.is_valid:  # never return a timetable the independent validator rejects
            return SolveResult(VERIFICATION_FAILED, sessions, report, pre, stats=stats)
        return SolveResult(OPTIMAL if status == cp_model.OPTIMAL else FEASIBLE, sessions, report, pre, stats=stats)
    if status == cp_model.INFEASIBLE:
        notes = diagnose(problem, min(30.0, opts.time_limit_s)) if opts.diagnose else []
        return SolveResult(INFEASIBLE, preflight=pre, diagnosis=notes, stats=stats)
    if status == cp_model.MODEL_INVALID:
        raise RuntimeError(f"Invalid CP-SAT model: {model.m.validate()}")
    return SolveResult(CANCELLED if cancelled[0] else TIMEOUT, preflight=pre, stats=stats)
