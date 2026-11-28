"""Tenant-leak suite: an institution can never read, change or reference another institution's data."""

import pytest

from apps.academics import models as m
from apps.accounts.models import User
from apps.timetables.models import GenerationJob, Timetable
from conftest import client_for

RESOURCES = {
    "departments": m.Department, "programs": m.Program, "rooms": m.Room, "courses": m.Course, "faculty": m.Faculty,
    "faculty-availability": m.FacultyAvailability, "terms": m.Term, "shifts": m.Shift, "batches": m.Batch,
    "elective-groups": m.ElectiveGroup, "assignments": m.TeachingAssignment, "users": User,
    "timetables": Timetable, "generation-jobs": GenerationJob, "invitations": None, "calendar-exceptions": None,
    "versions": None,
}


@pytest.fixture
def both(demo, other):
    Timetable.objects.create(institution=other["institution"], term=other["term"])
    GenerationJob.objects.create(institution=other["institution"], term=other["term"], status="SUCCEEDED")
    return demo, other


@pytest.mark.parametrize("resource", list(RESOURCES))
def test_lists_and_details_are_isolated(both, admin_client, resource):
    demo, other = both
    r = admin_client.get(f"/api/v1/{resource}/?page_size=1000")
    assert r.status_code == 200, r.data
    model = RESOURCES[resource]
    if model is None:
        return
    mine = {str(x["id"]) for x in r.data["results"]}
    theirs = {str(pk) for pk in model.objects.filter(institution=other["institution"]).values_list("id", flat=True)}
    assert theirs and not mine & theirs
    foreign = next(iter(theirs))
    assert admin_client.get(f"/api/v1/{resource}/{foreign}/").status_code == 404
    if resource not in ("users", "generation-jobs"):
        assert admin_client.patch(f"/api/v1/{resource}/{foreign}/", {}, format="json").status_code == 404
        assert admin_client.delete(f"/api/v1/{resource}/{foreign}/").status_code == 404


def test_cannot_reference_foreign_objects(both, admin_client):
    demo, other = both
    foreign_course = m.Course.objects.filter(institution=other["institution"]).first()
    batch = m.Batch.objects.filter(institution=demo["institution"], parent__isnull=True).first()
    fac = m.Faculty.objects.filter(institution=demo["institution"]).first()
    r = admin_client.post("/api/v1/assignments/", {"term": str(demo["term"].id), "course": str(foreign_course.id),
                                                   "batches": [str(batch.id)], "faculty": [str(fac.id)],
                                                   "sessions_per_week": 2}, format="json")
    assert r.status_code == 400 and "course" in r.data
    r = admin_client.post("/api/v1/generation-jobs/", {"term": str(other["term"].id)}, format="json")
    assert r.status_code == 400
    r = admin_client.post("/api/v1/preflight/", {"term": str(other["term"].id)}, format="json")
    assert r.status_code == 404


def test_institution_is_taken_from_identity_not_payload(both, admin_client):
    demo, other = both
    r = admin_client.post("/api/v1/rooms/", {"name": "X", "code": "X-1", "capacity": 10,
                                             "institution": str(other["institution"].id)}, format="json")
    assert r.status_code == 201
    assert m.Room.objects.get(id=r.data["id"]).institution_id == demo["institution"].id


@pytest.mark.parametrize("role", ["FACULTY", "STUDENT"])
def test_members_read_but_cannot_write(demo, role):
    user = User.objects.create_user(f"{role}@demo.edu", "x-Pass-123", role=role, institution=demo["institution"])
    c = client_for(user)
    assert c.get("/api/v1/rooms/").status_code == 200
    assert c.post("/api/v1/rooms/", {"name": "X", "code": "Y", "capacity": 5}, format="json").status_code == 403
    assert c.get("/api/v1/users/").status_code == 403
    assert c.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id)}, format="json").status_code == 403


def test_faculty_phone_numbers_are_admin_only(demo, admin_client):
    student = User.objects.create_user("st@demo.edu", "x-Pass-123", role="STUDENT", institution=demo["institution"])
    assert "phone" in admin_client.get("/api/v1/faculty/").data["results"][0]
    row = client_for(student).get("/api/v1/faculty/").data["results"][0]
    assert "phone" not in row and "full_name" in row
