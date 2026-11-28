import datetime as dt

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from apps.academics.models import Batch, Faculty, FacultyAvailability, Shift, TeachingAssignment
from apps.timetables.models import EntryFaculty, GenerationJob, TimetableEntry, TimetableVersion
from config.celery import app as celery_app


@pytest.fixture(autouse=True)
def eager():
    celery_app.conf.task_always_eager = True


def generate(client, captures, **body):
    with captures(execute=True):
        r = client.post("/api/v1/generation-jobs/", {"time_limit_s": 20, **body}, format="json")
    assert r.status_code == 201, r.data
    return GenerationJob.objects.get(pk=r.data["id"])


def test_preflight_and_generation_end_to_end(demo, admin_client, django_capture_on_commit_callbacks):
    term = demo["term"]
    pre = admin_client.post("/api/v1/preflight/", {"term": str(term.id)}, format="json").data
    assert pre["ok"], pre["issues"]
    job = generate(admin_client, django_capture_on_commit_callbacks, term=str(term.id))
    assert job.status == "SUCCEEDED", (job.error, job.diagnosis, job.preflight)
    version = job.result_version
    expected = sum(a.sessions_per_week for a in TeachingAssignment.objects.filter(term=term))
    assert version.status == "DRAFT" and version.entries.count() == expected
    report = admin_client.post(f"/api/v1/versions/{version.id}/validate/").data
    assert report["is_valid"] and report["is_publishable"], report["violations"][:3]
    batch = Batch.objects.filter(term=term, parent__isnull=True).first()
    rows = admin_client.get(f"/api/v1/versions/{version.id}/entries/?batch={batch.id}").data
    allowed = {str(batch.id), *(str(x) for x in batch.subgroups.values_list("id", flat=True))}
    assert rows and all(any(b["id"] in allowed for b in r["batches"]) for r in rows)
    assert any(r["kind"] == "LAB" for r in rows)  # sub-batch labs appear in the batch view
    detail = admin_client.get(f"/api/v1/generation-jobs/{job.id}/").data
    assert detail["result"]["solver_status"] in ("OPTIMAL", "FEASIBLE")


def test_locked_entries_survive_regeneration(demo, admin_client, django_capture_on_commit_callbacks):
    term = str(demo["term"].id)
    v1 = generate(admin_client, django_capture_on_commit_callbacks, term=term).result_version
    pinned = v1.entries.filter(kind="LECTURE", elective_group=None).order_by("weekday", "start_min").last()
    option = v1.entries.filter(elective_group__isnull=False).first()  # locking one elective option fixes its slot
    TimetableEntry.objects.filter(pk__in=[pinned.pk, option.pk]).update(is_locked=True)
    job = generate(admin_client, django_capture_on_commit_callbacks, term=term, base_version=str(v1.id))
    v2 = job.result_version
    assert v2 is not None, (job.status, job.preflight)
    assert v2.number == 2 and v2.parent_id == v1.id
    kept = v2.entries.get(assignment=pinned.assignment, weekday=pinned.weekday, start_min=pinned.start_min)
    assert kept.is_locked and kept.room_id == pinned.room_id
    assert v2.entries.filter(elective_group=option.elective_group, weekday=option.weekday,
                             start_min=option.start_min).count() == 2  # both options kept in the locked slot


def test_preflight_failure_is_explained(demo, admin_client, django_capture_on_commit_callbacks):
    fac = Faculty.objects.filter(institution=demo["institution"], assignments__isnull=False).first()
    for d in range(1, 8):
        FacultyAvailability.objects.create(institution=demo["institution"], faculty=fac, weekday=d, start_min=0,
                                           end_min=1440)
    job = generate(admin_client, django_capture_on_commit_callbacks, term=str(demo["term"].id))
    assert job.status == "PREFLIGHT_FAILED" and job.result_version is None
    assert "FACULTY_NEVER_AVAILABLE" in {i["code"] for i in job.preflight["issues"]}


def test_database_forbids_double_booking_and_published_changes(demo, admin_client, django_capture_on_commit_callbacks):
    version = generate(admin_client, django_capture_on_commit_callbacks, term=str(demo["term"].id)).result_version
    a, b = list(version.entries.exclude(room=None)[:2])
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
    with pytest.raises(IntegrityError), transaction.atomic():
        TimetableEntry.objects.filter(pk=b.pk).update(room=a.room, weekday=a.weekday, start_min=a.start_min,
                                                      end_min=a.end_min)
    link = EntryFaculty.objects.filter(entry=a).first()
    other = EntryFaculty.objects.filter(version=version).exclude(entry=a).first()
    with pytest.raises(IntegrityError), transaction.atomic():
        EntryFaculty.objects.filter(pk=other.pk).update(faculty=link.faculty, weekday=a.weekday, start_min=a.start_min,
                                                        end_min=a.end_min)
    TimetableVersion.objects.filter(pk=version.pk).update(status="PUBLISHED")
    for attempt in (
        lambda: TimetableEntry.objects.filter(pk=a.pk).update(is_locked=True),
        lambda: TimetableEntry.objects.filter(pk=a.pk).delete(),
        lambda: TimetableVersion.objects.filter(pk=version.pk).update(notes="changed"),
        lambda: TimetableVersion.objects.filter(pk=version.pk).delete(),
        lambda: EntryFaculty.objects.filter(entry=a).update(start_min=0),
    ):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic():
            attempt()


def test_shift_preview_and_validation(demo, admin_client):
    body = {"name": "Evening", "start_time": "13:00", "period_minutes": 45, "periods_per_day": 5,
            "working_days": [1, 2, 3], "breaks": [{"after_period": 2, "minutes": 15, "label": "Tea"}]}
    r = admin_client.post("/api/v1/shifts/preview/", body, format="json")
    assert r.status_code == 200
    slots = r.data["slots"][0]["slots"]
    assert [s["start_text"] for s in slots] == ["13:00", "13:45", "14:30", "14:45", "15:30", "16:15"]
    bad = {**body, "start_time": "22:00", "period_minutes": 60, "term": str(demo["term"].id)}
    assert admin_client.post("/api/v1/shifts/", bad, format="json").status_code == 400
    shift = Shift.objects.filter(term=demo["term"]).first()
    assert admin_client.get(f"/api/v1/shifts/{shift.id}/").data["slots"][0]["slots"][0]["start_text"] == "08:00"


def test_subgroup_follows_parent_shift(demo, admin_client):
    parent = Batch.objects.filter(term=demo["term"], parent__isnull=True).first()
    r = admin_client.post("/api/v1/batches/", {"term": str(demo["term"].id), "parent": str(parent.id), "name": "G3",
                                               "code": "G3-X", "strength": 20}, format="json")
    assert r.status_code == 201 and r.data["effective_shift"] == str(parent.shift_id)
    r = admin_client.post("/api/v1/batches/", {"term": str(demo["term"].id), "name": "No shift", "code": "NS",
                                               "strength": 20}, format="json")
    assert r.status_code == 400


def test_term_summary_and_calendar(demo, admin_client):
    term = demo["term"]
    assert admin_client.get(f"/api/v1/terms/{term.id}/summary/").data["batches"] == 4
    r = admin_client.post("/api/v1/calendar-exceptions/", {"term": str(term.id), "date": str(term.end_date + dt.timedelta(days=5)),
                                                          "kind": "HOLIDAY"}, format="json")
    assert r.status_code == 400
