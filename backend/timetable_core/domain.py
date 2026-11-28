"""Immutable domain model shared by the validator, preflight and solver."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from .timegrid import Shift

HARD = "HARD"  # clashes and rule breaks: never allowed in any saved version
INCOMPLETE = "INCOMPLETE"  # missing sessions: allowed in drafts, blocks publishing
SOFT = "SOFT"  # quality issues: reported and scored


@dataclass(frozen=True)
class Interval:
    day: int
    start: int
    end: int


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    capacity: int
    room_type: str = "LECTURE"
    features: frozenset[str] = frozenset()
    unavailable: tuple[Interval, ...] = ()  # e.g. maintenance or reserved hours (clock minutes)


@dataclass(frozen=True)
class Faculty:
    id: str
    name: str
    max_periods_per_day: int | None = None
    max_periods_per_week: int | None = None
    max_consecutive: int | None = None
    unavailable: tuple[Interval, ...] = ()
    avoid: tuple[Interval, ...] = ()
    preferred: tuple[Interval, ...] = ()


@dataclass(frozen=True)
class Group:
    """A batch (parent_id None) or a sub-batch such as a lab group."""

    id: str
    name: str
    size: int
    shift_id: str
    parent_id: str | None = None
    home_room_id: str | None = None


@dataclass(frozen=True)
class Requirement:
    """A teaching assignment: `sessions_per_week` sessions of `periods_per_session` periods."""

    id: str
    name: str
    course_id: str
    kind: str  # LECTURE | TUTORIAL | LAB
    group_ids: tuple[str, ...]
    faculty_ids: tuple[str, ...]
    sessions_per_week: int
    periods_per_session: int = 1
    room_type: str = "LECTURE"
    required_features: frozenset[str] = frozenset()
    fixed_room_id: str | None = None
    elective_group_id: str | None = None
    student_count: int | None = None
    max_per_day: int = 1


@dataclass(frozen=True)
class ElectiveGroup:
    id: str
    name: str


@dataclass(frozen=True)
class Placement:
    """A locked placement the solver must keep."""

    requirement_id: str
    day: int
    start: int
    end: int
    room_id: str | None = None


@dataclass
class Session:
    id: str
    requirement_id: str
    day: int
    start: int
    end: int
    room_id: str | None
    faculty_ids: tuple[str, ...]
    group_ids: tuple[str, ...]
    elective_group_id: str | None = None
    locked: bool = False
    first_period: int | None = None
    period_count: int | None = None


@dataclass(frozen=True)
class Weights:
    faculty_avoid: int = 6
    faculty_preferred: int = 2
    student_gap: int = 4
    faculty_daily_peak: int = 1
    consecutive: int = 5

    @classmethod
    def preset(cls, name: str) -> Weights:
        return {
            "balanced": cls(),
            "student": cls(student_gap=10, faculty_avoid=3, faculty_preferred=1, consecutive=3),
            "faculty": cls(student_gap=2, faculty_avoid=12, faculty_preferred=5, faculty_daily_peak=3, consecutive=8),
        }.get(name, cls())


@dataclass
class Problem:
    shifts: dict[str, Shift]
    rooms: dict[str, Room]
    faculty: dict[str, Faculty]
    groups: dict[str, Group]
    requirements: dict[str, Requirement]
    electives: dict[str, ElectiveGroup] = field(default_factory=dict)
    locks: list[Placement] = field(default_factory=list)
    weights: Weights = field(default_factory=Weights)

    @classmethod
    def build(cls, *, shifts, rooms, faculty, groups, requirements, electives=(), locks=(), weights=None):
        return cls(
            shifts={s.id: s for s in shifts},
            rooms={r.id: r for r in rooms},
            faculty={f.id: f for f in faculty},
            groups={g.id: g for g in groups},
            requirements={r.id: r for r in requirements},
            electives={e.id: e for e in electives},
            locks=list(locks),
            weights=weights or Weights(),
        )

    @cached_property
    def _children(self) -> dict[str, list[str]]:
        children: dict[str, list[str]] = {}
        for g in self.groups.values():
            if g.parent_id:
                children.setdefault(g.parent_id, []).append(g.id)
        return children

    def leaves_of(self, group_id: str) -> frozenset[str]:
        """Smallest student groups contained in a group. Two sessions share students iff their leaves intersect."""
        kids = self._children.get(group_id)
        if not kids:
            return frozenset([group_id])
        out: set[str] = set()
        for k in kids:
            out |= self.leaves_of(k)
        return frozenset(out)

    def audience_leaves(self, group_ids) -> frozenset[str]:
        out: set[str] = set()
        for g in group_ids:
            if g in self.groups:
                out |= self.leaves_of(g)
        return frozenset(out)

    def audience_size(self, req: Requirement) -> int:
        if req.student_count:
            return req.student_count
        return sum(self.groups[g].size for g in req.group_ids if g in self.groups)

    def elective_options(self, elective_id: str) -> list[Requirement]:
        return sorted((r for r in self.requirements.values() if r.elective_group_id == elective_id), key=lambda r: r.id)
