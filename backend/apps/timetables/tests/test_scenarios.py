"""Audit scenarios: every clash type is rejected through the real editing API, unavailability added after
generation is detected, regeneration repairs it, and publishing is refused while a hard violation exists."""

import pytest

from apps.academics.models import FacultyAvailability
from apps.timetables.models import GenerationJob, TimetableEntry
from config.celery import app as celery_app


@pytest.fixture
def draft(demo, admin_client, django_capture_on_commit_callbacks):
    celery_app.conf.task_always_eager = True
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id), "time_limit_s": 20}, format="json")
    return GenerationJob.objects.get(pk=r.data["id"]).result_version


def find_move(client, version, phrase):
    """A (class, target) pair whose drop target is blocked for the given reason."""
    for e in version.entries.filter(elective_group=None, is_locked=False).order_by("weekday", "start_min"):
        for t in client.get(f"/api/v1/versions/{version.id}/drop-targets/?entry={e.id}").data["targets"]:
            if t["status"] == "blocked" and any(phrase in r and not r.startswith("Room ") for r in t["reasons"]):
                return e, t
    raise AssertionError(f"no blocked target mentioning '{phrase}'")


def move(client, version, entry, weekday, start):
    version.refresh_from_db()
    return client.post(f"/api/v1/versions/{version.id}/changesets/", {"base_revision": version.revision, "ops": [
        {"op": "move", "entry": str(entry.id), "weekday": weekday, "start_min": start}]}, format="json")


@pytest.mark.parametrize("phrase,code", [("is double-booked", "FACULTY_CLASH"), ("has two classes at once", "BATCH_CLASH")])
def test_faculty_and_batch_clashes_are_rejected(draft, admin_client, phrase, code):
    entry, target = find_move(admin_client, draft, phrase)
    r = move(admin_client, draft, entry, target["weekday"], target["start_min"])
    assert r.status_code == 422 and code in {v["code"] for v in r.data["new_violations"]}
    entry.refresh_from_db()
    assert (entry.weekday, entry.start_min) != (target["weekday"], target["start_min"])  # nothing was saved


def test_room_clash_is_rejected(draft, admin_client):
    for e in draft.entries.exclude(room=None):
        other = draft.entries.filter(weekday=e.weekday, start_min=e.start_min, room__room_type=e.room.room_type,
                                     room__capacity__gte=e.room.capacity).exclude(room=e.room).first()
        if other:
            draft.refresh_from_db()
            r = admin_client.post(f"/api/v1/versions/{draft.id}/changesets/", {"base_revision": draft.revision, "ops": [
                {"op": "room", "entry": str(e.id), "room": str(other.room_id)}]}, format="json")
            assert r.status_code == 422 and "ROOM_CLASH" in {v["code"] for v in r.data["new_violations"]}
            return
    pytest.fail("no two classes share a start time with compatible rooms")


def test_unavailability_added_later_is_detected_blocks_publish_and_is_repaired(draft, admin_client, demo,
                                                                            django_capture_on_commit_callbacks):
    entry = draft.entries.filter(elective_group=None, kind="LECTURE").first()
    teacher = entry.faculty_links.first().faculty
    FacultyAvailability.objects.create(institution=demo["institution"], faculty=teacher, weekday=entry.weekday,
                                       start_min=entry.start_min, end_min=entry.end_min, kind="UNAVAILABLE")
    report = admin_client.post(f"/api/v1/versions/{draft.id}/validate/").data
    assert not report["is_valid"] and "FACULTY_UNAVAILABLE" in {v["code"] for v in report["violations"]}
    pub = admin_client.post(f"/api/v1/versions/{draft.id}/publish/", {"effective_from": str(demo["term"].start_date)},
                            format="json")
    assert pub.status_code == 422  # never publish a timetable that breaks a hard rule
    # Moving another of this teacher's classes into the unavailable time is rejected too.
    other = TimetableEntry.objects.filter(version=draft, faculty_links__faculty=teacher, elective_group=None,
                                          period_count=entry.period_count).exclude(pk=entry.pk).first()
    if other:
        r = move(admin_client, draft, other, entry.weekday, entry.start_min)
        assert r.status_code in (400, 422)
    # Regenerating from this draft (keeping nothing locked) produces a clean timetable that respects the new rule.
    with django_capture_on_commit_callbacks(execute=True):
        job = admin_client.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id), "time_limit_s": 20,
                                                             "base_version": str(draft.id)}, format="json")
    v2 = GenerationJob.objects.get(pk=job.data["id"]).result_version
    assert v2 and admin_client.post(f"/api/v1/versions/{v2.id}/validate/").data["is_publishable"]
    assert not TimetableEntry.objects.filter(version=v2, faculty_links__faculty=teacher, weekday=entry.weekday,
                                             start_min__lt=entry.end_min, end_min__gt=entry.start_min).exists()
