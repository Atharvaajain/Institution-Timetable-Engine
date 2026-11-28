"""Deterministic synthetic institutions for tests and benchmarks."""

from __future__ import annotations

import random

from .domain import ElectiveGroup, Faculty, Group, Interval, Problem, Requirement, Room
from .timegrid import Break, Shift

MORNING = Shift("sh-m", "Morning", 8 * 60, 50, 7, (1, 2, 3, 4, 5, 6),
                (Break(2, 10, "Tea"), Break(4, 40, "Lunch")), ((6, 4),))
DAY = Shift("sh-d", "Day", 9 * 60 + 30, 55, 6, (1, 2, 3, 4, 5), (Break(3, 45, "Lunch"),))


def institution(n_batches: int = 4, seed: int = 0, electives: bool = True, unavailability: bool = True,
                lectures: int = 5, labs: int = 2) -> Problem:
    rnd = random.Random(seed)
    shifts = [MORNING, DAY]
    rooms = [Room(f"lr{i}", f"LR-{i}", 70) for i in range(n_batches + 2)]
    rooms += [Room(f"lab{i}", f"Lab-{i}", 36, "LAB", frozenset({"computers"})) for i in range(n_batches // 2 + 2)]
    n_fac = n_batches * 2 + 3
    faculty = []
    for i in range(n_fac):
        unavailable = ()
        if unavailability and rnd.random() < 0.3:
            day = rnd.randint(1, 5)
            unavailable = (Interval(day, 8 * 60, 12 * 60),)
        avoid = (Interval(rnd.randint(1, 5), 14 * 60, 17 * 60),) if rnd.random() < 0.3 else ()
        faculty.append(Faculty(f"f{i}", f"Prof-{i}", max_periods_per_day=6, max_periods_per_week=24,
                               max_consecutive=3, unavailable=unavailable, avoid=avoid))
    groups, reqs = [], []
    fi = 0

    def next_faculty():
        nonlocal fi
        fi += 1
        return faculty[fi % n_fac].id

    for b in range(n_batches):
        shift = shifts[b % 2]
        gid = f"b{b}"
        groups.append(Group(gid, f"Batch-{b}", 60, shift.id, home_room_id=f"lr{b}"))
        subs = [Group(f"{gid}-g{j}", f"Batch-{b}/G{j + 1}", 30, shift.id, parent_id=gid) for j in range(2)]
        groups += subs
        for c in range(lectures):
            reqs.append(Requirement(f"{gid}-c{c}", f"C{b}{c} Lecture", f"c{b}{c}", "LECTURE", (gid,),
                                    (next_faculty(),), 3))
        for lab in range(labs):
            for sub in subs:
                reqs.append(Requirement(f"{sub.id}-l{lab}", f"L{b}{lab} Lab", f"l{b}{lab}", "LAB", (sub.id,),
                                        (next_faculty(),), 1, 2, "LAB", frozenset({"computers"})))
    electives_ = []
    if electives and n_batches >= 4:
        e = ElectiveGroup("e0", "Open Elective")
        electives_.append(e)
        batches = (groups[0].id, groups[6].id)  # batches 0 and 2: same (morning) shift
        for o in range(2):
            reqs.append(Requirement(f"e0-o{o}", f"Elective option {o + 1}", f"eo{o}", "LECTURE", batches,
                                    (next_faculty(),), 2, student_count=60, elective_group_id="e0"))
    return Problem.build(shifts=shifts, rooms=rooms, faculty=faculty, groups=groups, requirements=reqs,
                         electives=electives_)
