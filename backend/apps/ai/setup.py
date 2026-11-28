"""AI setup assistant: natural language -> structured proposal -> admin review -> explicit confirmation.

The proposal is validated by running it through the *same* DRF serializers used by the manual data screens inside
a transaction that is always rolled back (dry run). Confirmation re-runs the same code and commits.
The assistant can never touch timetables: the schema has no timetable entities.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from django.db import transaction

from apps.academics import models as m
from apps.academics import serializers as s

from .providers import get_provider

SECTIONS = ["departments", "programs", "rooms", "faculty", "courses", "shifts", "batches", "assignments"]

SYSTEM = """You convert a college administrator's description into JSON for a timetabling system.
Return ONLY a JSON object with these optional arrays (omit unknown fields, never invent people's emails):
departments: [{code, name, parent_code?}]
programs: [{code, name, department_code}]
rooms: [{code, name, room_type: LECTURE|LAB|SEMINAR|TUTORIAL, capacity, building?, features?: [string]}]
faculty: [{employee_code, full_name, department_code?, designation?, max_periods_per_day?, max_periods_per_week?}]
courses: [{code, name, department_code?, credits?, lecture_hours?, tutorial_hours?, lab_hours?}]
shifts: [{name, start_time: "HH:MM", period_minutes, periods_per_day, working_days: [1-7, Monday=1],
          breaks?: [{after_period, minutes, label}], lab_block_periods?}]
batches: [{code, name, shift (shift name), strength, semester?, section?, program_code?, department_code?,
           subgroups?: [{code, name, strength}]}]
assignments: [{course_code, kind: LECTURE|TUTORIAL|LAB, batch_codes: [..], faculty_codes: [employee codes],
               sessions_per_week, periods_per_session?}]
Use short uppercase codes. Labs normally use periods_per_session 2 and room_type LAB."""


class SetupError(Exception):
    pass


def from_prompt(prompt: str) -> tuple[dict, str]:
    provider = get_provider()
    out = provider.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt[:8000]}], json_mode=True)
    text = (out.get("content") or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SetupError("The AI response was not valid JSON. Try rephrasing.") from exc
    return normalise(data), provider.name


def normalise(data) -> dict:
    if not isinstance(data, dict):
        raise SetupError("The proposal must be a JSON object.")
    return {k: [x for x in data.get(k) or [] if isinstance(x, dict)] for k in SECTIONS}


class _Rollback(Exception):
    pass


def _apply(proposal: dict, *, user, term) -> dict:
    ctx = {"request": SimpleNamespace(user=user)}
    inst = user.institution_id
    errors, created, reused = [], {k: 0 for k in SECTIONS}, {k: 0 for k in SECTIONS}
    ids: dict[str, dict[str, str]] = {k: {} for k in SECTIONS}

    def existing(model, field, value):
        return model.objects.filter(institution_id=inst, **{field: value}).first()

    def save(section, label, serializer_cls, data, model, key_field, key_value, extra=None):
        if key_value in (None, ""):
            errors.append({"section": section, "item": label, "errors": {key_field: ["Required."]}})
            return None
        found = existing(model, key_field, key_value) if key_field else None
        if found:
            reused[section] += 1
            ids[section][str(key_value)] = str(found.id)
            return found
        ser = serializer_cls(data=data, context=ctx)
        if not ser.is_valid():
            errors.append({"section": section, "item": label, "errors": ser.errors})
            return None
        obj = ser.save(institution_id=inst, **(extra or {}))
        created[section] += 1
        ids[section][str(key_value)] = str(obj.id)
        return obj

    ref = lambda section, code: ids[section].get(str(code)) if code else None  # noqa: E731

    for d in proposal.get("departments", []):
        save("departments", d.get("code"), s.DepartmentSerializer,
             {"code": d.get("code"), "name": d.get("name"), "parent": ref("departments", d.get("parent_code"))},
             m.Department, "code", d.get("code"))
    for d in proposal.get("programs", []):
        save("programs", d.get("code"), s.ProgramSerializer, {"code": d.get("code"), "name": d.get("name"),
             "department": ref("departments", d.get("department_code"))}, m.Program, "code", d.get("code"))
    for d in proposal.get("rooms", []):
        save("rooms", d.get("code"), s.RoomSerializer, {**{k: d.get(k) for k in ("code", "name", "room_type", "capacity", "building")
             if d.get(k) is not None}, "features": d.get("features") or []}, m.Room, "code", d.get("code"))
    for d in proposal.get("courses", []):
        data = {k: d.get(k) for k in ("code", "name", "credits", "lecture_hours", "tutorial_hours", "lab_hours") if d.get(k) is not None}
        save("courses", d.get("code"), s.CourseSerializer, {**data, "department": ref("departments", d.get("department_code"))},
             m.Course, "code", d.get("code"))
    for d in proposal.get("faculty", []):
        data = {k: d.get(k) for k in ("employee_code", "full_name", "designation", "max_periods_per_day", "max_periods_per_week")
                if d.get(k) is not None}
        save("faculty", d.get("employee_code"), s.FacultySerializer, {**data, "department": ref("departments", d.get("department_code"))},
             m.Faculty, "employee_code", d.get("employee_code"))
    if any(proposal.get(k) for k in ("shifts", "batches", "assignments")) and term is None:
        errors.append({"section": "term", "item": "term", "errors": {"term": ["Select an academic term first."]}})
        raise _Rollback
    shift_ids = {}
    for d in proposal.get("shifts", []):
        found = m.Shift.objects.filter(term=term, name=d.get("name")).first()
        if found:
            reused["shifts"] += 1
            shift_ids[d.get("name")] = str(found.id)
            continue
        obj = save("shifts", d.get("name"), s.ShiftSerializer, {**d, "term": str(term.id)}, m.Shift, None, d.get("name"))
        if obj:
            shift_ids[d.get("name")] = str(obj.id)
    for d in proposal.get("batches", []):
        if m.Batch.objects.filter(term=term, code=d.get("code")).exists():
            reused["batches"] += 1
            ids["batches"][d.get("code")] = str(m.Batch.objects.get(term=term, code=d.get("code")).id)
            continue
        parent = save("batches", d.get("code"), s.BatchSerializer, {
            "term": str(term.id), "code": d.get("code"), "name": d.get("name"), "strength": d.get("strength"),
            "semester": d.get("semester"), "section": d.get("section") or "", "shift": shift_ids.get(d.get("shift")),
            "program": ref("programs", d.get("program_code")), "department": ref("departments", d.get("department_code"))},
            m.Batch, None, d.get("code"))
        for sub in d.get("subgroups") or []:
            if parent:
                save("batches", sub.get("code"), s.BatchSerializer, {"term": str(term.id), "parent": str(parent.id),
                     "code": sub.get("code"), "name": sub.get("name"), "strength": sub.get("strength")}, m.Batch, None, sub.get("code"))
    for i, d in enumerate(proposal.get("assignments", [])):
        course = ref("courses", d.get("course_code")) or getattr(existing(m.Course, "code", d.get("course_code")), "id", None)
        fac = [ref("faculty", c) or getattr(existing(m.Faculty, "employee_code", c), "id", None) for c in d.get("faculty_codes") or []]
        bat = [ids["batches"].get(c) or getattr(m.Batch.objects.filter(term=term, code=c).first(), "id", None)
               for c in d.get("batch_codes") or []]
        kind = d.get("kind", "LECTURE")
        save("assignments", f"{d.get('course_code')} #{i + 1}", s.TeachingAssignmentSerializer, {
            "term": str(term.id), "course": str(course) if course else None, "kind": kind,
            "batches": [str(b) for b in bat if b], "faculty": [str(f) for f in fac if f],
            "sessions_per_week": d.get("sessions_per_week"), "periods_per_session": d.get("periods_per_session") or (2 if kind == "LAB" else 1),
            "room_type": d.get("room_type") or ("LAB" if kind == "LAB" else "LECTURE")}, m.TeachingAssignment, None, i)
        if None in fac or None in bat:
            errors.append({"section": "assignments", "item": d.get("course_code"),
                           "errors": {"references": ["Unknown faculty or batch code."]}})
    return {"errors": errors, "created": created, "reused": reused}


def validate(proposal: dict, *, user, term) -> dict:
    """Dry run: everything is executed and then rolled back."""
    result = {"errors": [{"section": "term", "item": "term", "errors": {"term": ["Select an academic term first."]}}],
              "created": {}, "reused": {}}
    try:
        with transaction.atomic():
            result = _apply(proposal, user=user, term=term)
            raise _Rollback
    except _Rollback:
        pass
    result["ok"] = not result["errors"]
    return result


def apply(proposal: dict, *, user, term) -> dict:
    with transaction.atomic():
        try:
            result = _apply(proposal, user=user, term=term)
        except _Rollback:
            result = {"errors": ["Select an academic term first."]}
        if result["errors"]:
            transaction.set_rollback(True)
            raise SetupError("The proposal no longer validates. Review the errors and try again.")
    return result
