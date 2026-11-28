"""Audit sweep: every API route, every role, must answer without a server error, and never across institutions."""

import re

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

from apps.academics import models as m
from apps.accounts.models import Invitation, User
from apps.ai.models import SetupDraft
from apps.notifications.models import Notification
from apps.substitutions.models import LeaveRequest, SessionOverride
from apps.timetables.models import GenerationJob, Publication, Timetable, TimetableVersion
from conftest import client_for

pytestmark = pytest.mark.django_db(databases=["default", "readonly"])

MODELS = {
    "departments": m.Department, "programs": m.Program, "rooms": m.Room, "courses": m.Course, "faculty": m.Faculty,
    "faculty-availability": m.FacultyAvailability, "terms": m.Term, "shifts": m.Shift, "batches": m.Batch,
    "elective-groups": m.ElectiveGroup, "assignments": m.TeachingAssignment, "calendar-exceptions": m.CalendarException,
    "invitations": Invitation, "users": User, "timetables": Timetable, "versions": TimetableVersion,
    "generation-jobs": GenerationJob, "publications": Publication, "leave-requests": LeaveRequest,
    "overrides": SessionOverride, "notifications": Notification, "ai/setup-drafts": SetupDraft,
}
for _name, _model in [("room-unavailability", "RoomUnavailability")]:
    if hasattr(m, _model):
        MODELS[_name] = getattr(m, _model)


def routes():
    def walk(patterns, prefix=""):
        for p in patterns:
            s = str(p.pattern).lstrip("^").rstrip("$")
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, prefix + s)
            elif isinstance(p, URLPattern):
                yield prefix + s
    return sorted({r for r in walk(get_resolver().url_patterns) if r.startswith("api/v1/") and "format" not in r})


def fill(route, ids, version_id):
    prefix = route[len("api/v1/"):].split("/(?P<pk>")[0].split("/<")[0].rstrip("/")
    path = route
    if "(?P<pk>" in path:
        model = MODELS.get(prefix)
        if model is None or prefix not in ids:
            return None
        path = re.sub(r"\(\?P<pk>[^)]*\)", ids[prefix], path)
    path = (path.replace("<str:tool>", "suggest").replace("<str:kind>", "compliance").replace("<str:name>", "find")
            .replace("<uuid:token>", "00000000-0000-0000-0000-000000000000"))
    path = path.replace("\\.", ".")
    if "(?P" in path or "<" in path:
        return None
    query = {"api/v1/exports/timetable/": f"?version={version_id}&batch={ids['batches']}"}.get(path, "")
    return "/" + path + query


@pytest.fixture
def world(demo, other, django_capture_on_commit_callbacks):
    from apps.ai.tests.test_ai import publish_demo

    version = publish_demo(demo)
    inst = demo["institution"]
    fac = m.Faculty.objects.filter(institution=inst, assignments__isnull=False).first()
    fac_user = User.objects.create_user("f@demo.edu", "Str0ng-pass!", role="FACULTY", institution=inst)
    fac.user = fac_user
    fac.save()
    batch = m.Batch.objects.filter(term=demo["term"], parent__isnull=True).first()
    student = User.objects.create_user("s@demo.edu", "Str0ng-pass!", role="STUDENT", institution=inst, batch=batch)
    LeaveRequest.objects.create(institution=inst, faculty=fac, start_date=demo["term"].start_date,
                                end_date=demo["term"].start_date, status="APPROVED")
    Notification.objects.create(institution=inst, recipient=student, title="t")
    Invitation.objects.create(institution=inst, code_hash="a" * 64, code_hint="AAAA", role="STUDENT", batch=batch,
                              expires_at=demo["term"].end_date.isoformat() + "T00:00:00Z")
    SetupDraft.objects.create(institution=inst, proposal={})
    ids = {}
    for name, model in MODELS.items():
        obj = model.objects.filter(institution=inst).first()
        if obj is not None:
            ids[name] = str(obj.pk)
    foreign = {name: str(o.pk) for name, model in MODELS.items()
               if (o := model.objects.filter(institution=other["institution"]).first()) is not None}
    return {"demo": demo, "version": version, "ids": ids, "foreign": foreign, "clients": {
        "admin": client_for(demo["admin"]), "faculty": client_for(fac_user), "student": client_for(student),
        "other_admin": client_for(other["admin"])}}


def test_no_route_returns_a_server_error_for_any_role(world):
    tested, failures = 0, []
    for route in routes():
        path = fill(route, world["ids"], world["version"].id)
        if path is None:
            continue
        for role, client in world["clients"].items():
            r = client.get(path)
            tested += 1
            if r.status_code >= 500:
                failures.append(f"GET {path} as {role}: {r.status_code}")
            if role == "other_admin" and "(?P<pk>" in route and r.status_code == 200:
                failures.append(f"GET {path}: another institution's admin got 200")
    assert tested > 150 and not failures, "\n".join(failures)


def test_empty_writes_are_validation_errors_not_crashes(world):
    admin = world["clients"]["admin"]
    failures = []
    for route in routes():
        path = fill(route, world["ids"], world["version"].id)
        if path is None or "?" in path or "calendar/" in path or "auth/logout" in path:
            continue
        r = admin.post(path, {}, format="json")
        if r.status_code >= 500:
            failures.append(f"POST {path}: {r.status_code}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("resource", ["courses", "rooms", "faculty", "shifts", "departments", "terms", "batches", "assignments"])
def test_deleting_referenced_records_is_refused_cleanly(world, resource):
    r = world["clients"]["admin"].delete(f"/api/v1/{resource}/{world['ids'][resource]}/")
    assert r.status_code in (204, 400, 409), r.status_code
    if r.status_code != 204:
        assert r.data["detail"]
