"""Conversion between database rows and the pure-Python timetable_core domain."""

from __future__ import annotations

import hashlib

from django.db.models import Prefetch, Q

from apps.academics.models import (
    AvailabilityKind,
    Batch,
    ElectiveGroup,
    Faculty,
    Room,
    TeachingAssignment,
    Term,
)
from timetable_core.domain import ElectiveGroup as CoreElective
from timetable_core.domain import Faculty as CoreFaculty
from timetable_core.domain import Group, Interval, Placement, Problem, Requirement, Session, Weights
from timetable_core.domain import Room as CoreRoom

from .models import EntryBatch, EntryFaculty, TimetableEntry, TimetableVersion


def build_problem(term: Term, *, locks=(), weights: Weights | None = None, assignment_ids=(), room_ids=(),
                  faculty_ids=()) -> Problem:
    """Active term data plus any extra records referenced by an existing version (for validation)."""
    inst = term.institution_id
    rooms = (Room.objects.filter(Q(is_active=True) | Q(id__in=list(room_ids)), institution_id=inst)
             .prefetch_related("unavailability"))
    faculty = (Faculty.objects.filter(Q(is_active=True) | Q(id__in=list(faculty_ids)), institution_id=inst)
               .prefetch_related("availability"))
    batches = Batch.objects.filter(term=term).select_related("parent")
    assignments = (TeachingAssignment.objects.filter(Q(is_active=True) | Q(id__in=list(assignment_ids)), term=term)
                   .select_related("course").prefetch_related(Prefetch("batches", Batch.objects.only("id")),
                                                              Prefetch("faculty", Faculty.objects.only("id"))))

    def core_faculty(f):
        by_kind = {k: tuple(Interval(a.weekday, a.start_min, a.end_min) for a in f.availability.all() if a.kind == k)
                   for k in AvailabilityKind.values}
        return CoreFaculty(str(f.id), f.full_name, f.max_periods_per_day, f.max_periods_per_week, f.max_consecutive,
                           by_kind[AvailabilityKind.UNAVAILABLE], by_kind[AvailabilityKind.AVOID],
                           by_kind[AvailabilityKind.PREFERRED])

    return Problem.build(
        shifts=[s.to_core() for s in term.shifts.all()],
        rooms=[CoreRoom(str(r.id), r.code, r.capacity, r.room_type, frozenset(r.features),
                        tuple(Interval(u.weekday, u.start_min, u.end_min) for u in r.unavailability.all())) for r in rooms],
        faculty=[core_faculty(f) for f in faculty],
        groups=[Group(str(b.id), b.name, b.strength, str(b.effective_shift_id), str(b.parent_id) if b.parent_id else None,
                      str(b.home_room_id) if b.home_room_id else None) for b in batches],
        requirements=[Requirement(
            id=str(a.id), name=a.label, course_id=str(a.course_id), kind=a.kind,
            group_ids=tuple(sorted(str(b.id) for b in a.batches.all())),
            faculty_ids=tuple(sorted(str(f.id) for f in a.faculty.all())),
            sessions_per_week=a.sessions_per_week, periods_per_session=a.periods_per_session, room_type=a.room_type,
            required_features=frozenset(a.required_features), fixed_room_id=str(a.fixed_room_id) if a.fixed_room_id else None,
            elective_group_id=str(a.elective_group_id) if a.elective_group_id else None, student_count=a.student_count,
            max_per_day=a.max_per_day) for a in assignments],
        electives=[CoreElective(str(e.id), e.name) for e in ElectiveGroup.objects.filter(term=term)],
        locks=list(locks), weights=weights,
    )


def version_entries(version: TimetableVersion):
    return (version.entries.select_related("room", "course")
            .prefetch_related("faculty_links__faculty", "batch_links__batch"))


def entry_to_session(e: TimetableEntry) -> Session:
    return Session(id=str(e.id), requirement_id=str(e.assignment_id), day=e.weekday, start=e.start_min, end=e.end_min,
                   room_id=str(e.room_id) if e.room_id else None,
                   faculty_ids=tuple(sorted(str(x.faculty_id) for x in e.faculty_links.all())),
                   group_ids=tuple(sorted(str(x.batch_id) for x in e.batch_links.all())),
                   elective_group_id=str(e.elective_group_id) if e.elective_group_id else None, locked=e.is_locked,
                   first_period=e.first_period, period_count=e.period_count)


def problem_for_version(version: TimetableVersion, entries=None, **kw) -> tuple[Problem, list[Session]]:
    entries = list(entries if entries is not None else version_entries(version))
    sessions = [entry_to_session(e) for e in entries]
    problem = build_problem(version.timetable.term, assignment_ids={s.requirement_id for s in sessions},
                            room_ids={s.room_id for s in sessions if s.room_id},
                            faculty_ids={f for s in sessions for f in s.faculty_ids}, **kw)
    return problem, sessions


def locks_from(version: TimetableVersion) -> list[Placement]:
    return [Placement(str(e.assignment_id), e.weekday, e.start_min, e.end_min, str(e.room_id) if e.room_id else None)
            for e in version.entries.filter(is_locked=True)]


def content_hash(sessions: list[Session]) -> str:
    rows = sorted((s.requirement_id, s.day, s.start, s.end, s.room_id or "", ",".join(s.faculty_ids), ",".join(s.group_ids))
                  for s in sessions)
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def write_sessions(version: TimetableVersion, sessions: list[Session], problem: Problem) -> None:
    """Bulk-insert sessions as entries (caller holds the transaction)."""
    assignments = {str(a.id): a for a in TeachingAssignment.objects.filter(id__in={s.requirement_id for s in sessions})
                   .select_related("course")}
    inst = version.institution_id
    entries, fac_links, batch_links = [], [], []
    for s in sessions:
        a = assignments[s.requirement_id]
        group = problem.groups[s.group_ids[0]]
        e = TimetableEntry(institution_id=inst, version=version, assignment=a, course_id=a.course_id, kind=a.kind,
                           label=a.label, elective_group_id=s.elective_group_id, room_id=s.room_id,
                           shift_id=group.shift_id, weekday=s.day, start_min=s.start, end_min=s.end,
                           first_period=s.first_period, period_count=s.period_count or a.periods_per_session,
                           is_locked=s.locked)
        entries.append(e)
        fac_links += [EntryFaculty(institution_id=inst, entry=e, faculty_id=f, version=version, weekday=s.day,
                                   start_min=s.start, end_min=s.end) for f in s.faculty_ids]
        batch_links += [EntryBatch(institution_id=inst, entry=e, batch_id=g, version=version) for g in s.group_ids]
    TimetableEntry.objects.bulk_create(entries)
    EntryFaculty.objects.bulk_create(fac_links)
    EntryBatch.objects.bulk_create(batch_links)
