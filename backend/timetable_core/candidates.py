"""Candidate placements and rooms (domain filtering) shared by preflight and the solver."""

from __future__ import annotations

from .domain import Problem, Requirement, Room
from .timegrid import Block, blocks, overlaps


def slot_blocks(problem: Problem, req: Requirement) -> list[Block]:
    """Blocks valid for every audience group's shift (intersection by exact clock minutes)."""
    common: dict[tuple, Block] | None = None
    for gid in req.group_ids:
        group = problem.groups.get(gid)
        shift = problem.shifts.get(group.shift_id) if group else None
        found = {b.key: b for b in blocks(shift, req.periods_per_session)} if shift else {}
        common = found if common is None else {k: v for k, v in common.items() if k in found}
    return sorted((common or {}).values(), key=lambda b: b.key)


def faculty_free(problem: Problem, faculty_ids, block: Block) -> bool:
    for fid in faculty_ids:
        f = problem.faculty.get(fid)
        if f and any(iv.day == block.day and overlaps(block.start, block.end, iv.start, iv.end) for iv in f.unavailable):
            return False
    return True


def available_blocks(problem: Problem, req: Requirement) -> list[Block]:
    return [b for b in slot_blocks(problem, req) if faculty_free(problem, req.faculty_ids, b)]


def room_fits(problem: Problem, req: Requirement, room: Room) -> bool:
    return (room.room_type == req.room_type and req.required_features <= room.features
            and room.capacity >= problem.audience_size(req))


def room_candidates(problem: Problem, req: Requirement, *, use_home_rooms: bool = True) -> list[Room]:
    if req.fixed_room_id:
        room = problem.rooms.get(req.fixed_room_id)
        return [room] if room and room_fits(problem, req, room) else []
    if use_home_rooms and req.kind != "LAB" and len(req.group_ids) == 1:
        home = problem.groups[req.group_ids[0]].home_room_id if req.group_ids[0] in problem.groups else None
        room = problem.rooms.get(home) if home else None
        if room and room_fits(problem, req, room):
            return [room]
    return sorted((r for r in problem.rooms.values() if room_fits(problem, req, r)), key=lambda r: (r.capacity, r.id))


def union_minutes(intervals) -> int:
    """Total minutes covered by (day, start, end) intervals."""
    total = 0
    by_day: dict[int, list[tuple[int, int]]] = {}
    for day, start, end in intervals:
        by_day.setdefault(day, []).append((start, end))
    for items in by_day.values():
        cur_s = cur_e = None
        for s, e in sorted(items):
            if cur_e is None or s > cur_e:
                if cur_e is not None:
                    total += cur_e - cur_s
                cur_s, cur_e = s, e
            else:
                cur_e = max(cur_e, e)
        if cur_e is not None:
            total += cur_e - cur_s
    return total
