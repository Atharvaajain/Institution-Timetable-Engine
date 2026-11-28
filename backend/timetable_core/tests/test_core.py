import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from timetable_core import synth
from timetable_core.domain import (
    ElectiveGroup,
    Faculty,
    Group,
    Interval,
    Placement,
    Problem,
    Requirement,
    Room,
    Session,
)
from timetable_core.preflight import preflight
from timetable_core.solver import FEASIBLE, INFEASIBLE, OPTIMAL, PREFLIGHT_FAILED, SolveOptions, solve
from timetable_core.timegrid import Break, Shift, blocks, describe, overlaps, periods_for_day, shift_errors
from timetable_core.validator import validate

A = Shift("A", "Morning", 9 * 60, 50, 6, (1, 2, 3, 4, 5), (Break(3, 30, "Lunch"),))  # 09:00 periods
B = Shift("B", "Late", 9 * 60 + 30, 50, 6, (1, 2, 3, 4, 5), (Break(2, 20, "Tea"),))  # 09:30, unaligned


def base_problem(**kw):
    rooms = [Room("r1", "R1", 60), Room("r2", "R2", 60), Room("lab", "Lab", 30, "LAB", frozenset({"pc"}))]
    faculty = [Faculty("f1", "Dr One"), Faculty("f2", "Dr Two"), Faculty("f3", "Dr Three")]
    groups = [Group("g1", "CSE-A", 60, "A"), Group("g1a", "CSE-A1", 30, "A", "g1"), Group("g1b", "CSE-A2", 30, "A", "g1"),
              Group("g2", "ECE-A", 60, "B")]
    reqs = [Requirement("math", "Maths", "m", "LECTURE", ("g1",), ("f1",), 3),
            Requirement("phy", "Physics", "p", "LECTURE", ("g2",), ("f1",), 3),
            Requirement("labA", "Lab A1", "l", "LAB", ("g1a",), ("f2",), 1, 2, "LAB", frozenset({"pc"})),
            Requirement("labB", "Lab A2", "l", "LAB", ("g1b",), ("f3",), 1, 2, "LAB", frozenset({"pc"}))]
    data = dict(shifts=[A, B], rooms=rooms, faculty=faculty, groups=groups, requirements=reqs)
    data.update(kw)
    return Problem.build(**data)


def S(sid, req, day, start, end, room, fac, groups, **kw):
    return Session(sid, req, day, start, end, room, tuple(fac), tuple(groups), **kw)


# ---- time grid -----------------------------------------------------------------------------------
def test_periods_and_breaks():
    p = periods_for_day(A, 1)
    assert [(x.start, x.end) for x in p[:4]] == [(540, 590), (590, 640), (640, 690), (720, 770)]
    assert periods_for_day(A, 6) == ()


def test_blocks_never_cross_breaks():
    starts = {b.first_period for b in blocks(A, 2) if b.day == 1}
    assert starts == {1, 2, 4, 5}  # 3-4 crosses lunch


def test_overlap_is_half_open():
    assert overlaps(540, 590, 570, 620)
    assert not overlaps(540, 590, 590, 640)


def test_shift_errors_and_describe():
    assert shift_errors(Shift("x", "x", 23 * 60, 60, 3, (1,))) == ["Mon schedule runs past midnight."]
    assert shift_errors(Shift("x", "x", 540, 50, 4, (1,), (Break(4, 10),)))
    slots = describe(A)[0]["slots"]
    assert [s["kind"] for s in slots].count("BREAK") == 1 and slots[3]["label"] == "Lunch"


# ---- validator -------------------------------------------------------------------------------------
def test_unaligned_shift_faculty_clash_detected_by_minutes():
    p = base_problem()
    # Maths period 1 of shift A (09:00-09:50) vs Physics period 1 of shift B (09:30-10:20): different period numbers.
    rep = validate(p, [S("a", "math", 1, 540, 590, "r1", ["f1"], ["g1"]), S("b", "phy", 1, 570, 620, "r2", ["f1"], ["g2"])],
                   completeness=False)
    assert [v.code for v in rep.hard] == ["FACULTY_CLASH"]


def test_touching_sessions_do_not_clash():
    p = base_problem()
    rep = validate(p, [S("a", "math", 1, 540, 590, "r1", ["f1"], ["g1"]), S("b", "math", 2, 590, 640, "r1", ["f1"], ["g1"])],
                   completeness=False)
    assert rep.is_valid


def test_subgroups_parallel_but_parent_clashes_with_child():
    p = base_problem()
    labs = [S("a", "labA", 1, 720, 820, "lab", ["f2"], ["g1a"]), S("b", "labB", 1, 720, 820, "r9", ["f3"], ["g1b"])]
    p.rooms["r9"] = Room("r9", "Lab 2", 30, "LAB", frozenset({"pc"}))
    assert validate(p, labs, completeness=False).is_valid
    rep = validate(p, labs + [S("c", "math", 1, 720, 770, "r1", ["f1"], ["g1"])], completeness=False)
    assert {v.code for v in rep.hard} == {"BATCH_CLASH"} and len(rep.hard) == 2


def test_room_rules_unavailability_slot_and_limits():
    p = base_problem(faculty=[Faculty("f1", "Dr One", max_periods_per_day=1, unavailable=(Interval(2, 540, 600),)),
                              Faculty("f2", "Dr Two"), Faculty("f3", "Dr Three")])
    rep = validate(p, [
        S("a", "labA", 1, 640, 770, "r1", ["f2"], ["g1a"]),  # crosses lunch, wrong room type/features
        S("b", "math", 2, 540, 590, "lab", ["f1"], ["g1"]),  # unavailable, lab too small
        S("c", "math", 3, 540, 590, "r1", ["f1"], ["g1"]),
        S("d", "math", 3, 640, 690, "r1", ["f1"], ["g1"]),  # twice a day + faculty daily max
    ])
    codes = {v.code for v in rep.violations}
    assert {"INVALID_SLOT", "ROOM_TYPE", "ROOM_FEATURES", "FACULTY_UNAVAILABLE", "ROOM_CAPACITY",
            "COURSE_DAILY_LIMIT", "FACULTY_DAILY_LIMIT", "UNSCHEDULED"} <= codes
    assert not rep.is_publishable


def test_elective_options_parallel_and_synchronised():
    p = base_problem()
    p.electives["e"] = ElectiveGroup("e", "Open Elective")
    p.requirements["o1"] = Requirement("o1", "AI", "ai", "LECTURE", ("g1",), ("f2",), 1, elective_group_id="e", student_count=30)
    p.requirements["o2"] = Requirement("o2", "IoT", "iot", "LECTURE", ("g1",), ("f3",), 1, elective_group_id="e", student_count=30)
    ok = [S("a", "o1", 1, 540, 590, "r1", ["f2"], ["g1"], elective_group_id="e"),
          S("b", "o2", 1, 540, 590, "r2", ["f3"], ["g1"], elective_group_id="e")]
    assert validate(p, ok, completeness=False).is_valid
    ok[1].start, ok[1].end = 590, 640
    assert [v.code for v in validate(p, ok, completeness=False).hard] == ["ELECTIVE_SYNC"]


# ---- preflight -------------------------------------------------------------------------------------
def test_preflight_explains_problems():
    p = base_problem(faculty=[Faculty("f1", "Dr One", max_periods_per_week=4), Faculty("f2", "Dr Two"),
                              Faculty("f3", "Dr Three", unavailable=tuple(Interval(d, 0, 1440) for d in range(1, 8)))])
    p.requirements["big"] = Requirement("big", "Seminar", "s", "LECTURE", ("g1",), ("f2",), 1, student_count=500)
    p.requirements["long"] = Requirement("long", "Long lab", "l", "LAB", ("g1a",), ("f2",), 1, 4, "LAB")
    codes = {i.code for i in preflight(p).issues}
    assert {"FACULTY_OVERLOAD", "FACULTY_NEVER_AVAILABLE", "NO_SUITABLE_ROOM", "BLOCK_DOES_NOT_FIT"} <= codes
    assert solve(p).status == PREFLIGHT_FAILED


def test_preflight_rejects_conflicting_locks():
    p = base_problem(locks=[Placement("math", 1, 540, 590, "r1"), Placement("phy", 1, 570, 620, "r2")])
    assert "LOCK_CONFLICT" in {i.code for i in preflight(p).issues}


# ---- solver ----------------------------------------------------------------------------------------
def test_solver_produces_verified_timetable_with_locks():
    p = base_problem(locks=[Placement("math", 2, 640, 690, "r2")])
    res = solve(p, SolveOptions(time_limit_s=10))
    assert res.status in (OPTIMAL, FEASIBLE) and res.report.is_publishable
    locked = [s for s in res.sessions if s.locked]
    assert len(locked) == 1 and (locked[0].day, locked[0].start, locked[0].room_id) == (2, 640, "r2")


def test_solver_respects_unavailability_and_avoids():
    fac = [Faculty("f1", "Dr One", unavailable=tuple(Interval(d, 540, 700) for d in (1, 2, 3)),
                   avoid=(Interval(4, 0, 1440),)), Faculty("f2", "Dr Two"), Faculty("f3", "Dr Three")]
    res = solve(base_problem(faculty=fac), SolveOptions(time_limit_s=10))
    assert res.ok and res.report.metrics["faculty_avoid_hits"] == 0


def test_synthetic_institution_with_electives():
    p = synth.institution(4, seed=3)
    res = solve(p, SolveOptions(time_limit_s=30))
    assert res.ok and res.report.is_publishable
    opts = sorted((s.day, s.start) for s in res.sessions if s.elective_group_id == "e0")
    assert opts[0::2] == opts[1::2]  # both options at identical times


def test_infeasible_is_diagnosed():
    # One faculty must teach two batches 5x/week each; the batches share one slot per day only.
    one = Shift("one", "Tiny", 540, 60, 1, (1, 2, 3, 4, 5))
    p = Problem.build(shifts=[one], rooms=[Room("r", "R", 99), Room("r2", "R2", 99)], faculty=[Faculty("f", "Dr Busy")],
                      groups=[Group("a", "A", 10, "one"), Group("b", "B", 10, "one")],
                      requirements=[Requirement("x", "X", "x", "LECTURE", ("a",), ("f",), 5),
                                    Requirement("y", "Y", "y", "LECTURE", ("b",), ("f",), 5)])
    res = solve(p, SolveOptions(time_limit_s=10))
    assert res.status in (PREFLIGHT_FAILED, INFEASIBLE)
    if res.status == INFEASIBLE:
        assert any("Dr Busy" in d for d in res.diagnosis)
    else:
        assert "FACULTY_NO_CAPACITY" in {i.code for i in res.preflight.issues}


def test_infeasible_core_names_the_conflict():
    one = Shift("one", "Tiny", 540, 60, 2, (1,))
    p = Problem.build(shifts=[one], rooms=[Room("r", "R", 99), Room("r2", "R2", 99)],
                      faculty=[Faculty("f", "Dr Busy"), Faculty("g", "Dr Free")],
                      groups=[Group("a", "A", 10, "one"), Group("b", "B", 10, "one")],
                      requirements=[Requirement("x", "X", "x", "LECTURE", ("a",), ("f",), 1),
                                    Requirement("y", "Y", "y", "LECTURE", ("b",), ("f",), 1),
                                    Requirement("z", "Z", "z", "LECTURE", ("b",), ("g",), 1)],
                      locks=[Placement("x", 1, 540, 600), Placement("z", 1, 600, 660)])
    res = solve(p, SolveOptions(time_limit_s=10))
    assert res.status == INFEASIBLE and len(res.diagnosis) > 1


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(n=st.integers(1, 5), seed=st.integers(0, 10_000), electives=st.booleans())
def test_property_solver_output_always_passes_validator(n, seed, electives):
    p = synth.institution(n, seed=seed, electives=electives, lectures=3, labs=1)
    res = solve(p, SolveOptions(time_limit_s=10, diagnose=False))
    if res.ok:
        assert validate(p, res.sessions).is_publishable
    else:
        assert res.status in (PREFLIGHT_FAILED, INFEASIBLE, "TIMEOUT")


@pytest.mark.parametrize("weights", ["student", "faculty"])
def test_weight_presets_solve(weights):
    from timetable_core.domain import Weights
    p = synth.institution(2, seed=1)
    p.weights = Weights.preset(weights)
    assert solve(p, SolveOptions(time_limit_s=10)).ok


# ---- room unavailability ---------------------------------------------------------------------------
def test_validator_flags_closed_room():
    p = base_problem(rooms=[Room("r1", "R1", 60, unavailable=(Interval(1, 0, 720),)), Room("r2", "R2", 60),
                            Room("lab", "Lab", 30, "LAB", frozenset({"pc"}))])
    rep = validate(p, [S("a", "math", 1, 540, 590, "r1", ["f1"], ["g1"])], completeness=False)
    assert [v.code for v in rep.hard] == ["ROOM_UNAVAILABLE"]


def test_solver_never_uses_a_room_while_it_is_closed():
    closed = tuple(Interval(d, 0, 1440) for d in (1, 2))  # fixed room closed Mon-Tue
    p = base_problem(rooms=[Room("r1", "R1", 60, unavailable=closed), Room("r2", "R2", 60),
                            Room("lab", "Lab", 30, "LAB", frozenset({"pc"}))])
    p.requirements["math"] = Requirement("math", "Maths", "m", "LECTURE", ("g1",), ("f1",), 3, fixed_room_id="r1")
    res = solve(p, SolveOptions(time_limit_s=10))
    assert res.ok
    math = [s for s in res.sessions if s.requirement_id == "math"]
    assert len(math) == 3 and all(s.room_id == "r1" and s.day not in (1, 2) for s in math)


def test_preflight_explains_a_fixed_room_that_is_almost_never_open():
    closed = tuple(Interval(d, 0, 1440) for d in (1, 2, 3, 4))
    p = base_problem(rooms=[Room("r1", "R1", 60, unavailable=closed), Room("r2", "R2", 60),
                            Room("lab", "Lab", 30, "LAB", frozenset({"pc"}))])
    p.requirements["math"] = Requirement("math", "Maths", "m", "LECTURE", ("g1",), ("f1",), 3, fixed_room_id="r1")
    assert "ROOM_UNAVAILABLE_FIXED" in {i.code for i in preflight(p).issues}


def test_locking_one_elective_option_fixes_the_whole_elective_slot():
    p = synth.institution(4, seed=3)
    first = solve(p, SolveOptions(time_limit_s=20))
    opt = next(s for s in first.sessions if s.elective_group_id)
    p.locks = [Placement(opt.requirement_id, opt.day, opt.start, opt.end, opt.room_id)]
    assert preflight(p).ok
    res = solve(p, SolveOptions(time_limit_s=20))
    assert res.ok and res.report.is_publishable
    at_lock = [s for s in res.sessions if s.elective_group_id and (s.day, s.start) == (opt.day, opt.start)]
    assert len(at_lock) == 2  # both options run in the locked slot
    sibling = next(s for s in first.sessions if s.elective_group_id and s.requirement_id != opt.requirement_id)
    p.locks.append(Placement(sibling.requirement_id, (opt.day % 5) + 1, opt.start, opt.end))
    p.locks.append(Placement(sibling.requirement_id, ((opt.day + 1) % 5) + 1, opt.start, opt.end))
    assert "LOCK_ELECTIVE_TIMES" in {i.code for i in preflight(p).issues}
