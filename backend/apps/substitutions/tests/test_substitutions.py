import datetime as dt

import pytest
from rest_framework.test import APIClient

from apps.academics.models import Batch, CalendarException, Faculty
from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.substitutions.models import SessionOverride
from apps.timetables.models import EntryFaculty, GenerationJob
from config.celery import app as celery_app
from conftest import client_for


@pytest.fixture
def live(demo, admin_client, django_capture_on_commit_callbacks):
    """Demo institution with a published timetable effective since the start of the term."""
    celery_app.conf.task_always_eager = True
    batch = Batch.objects.filter(term=demo["term"], parent__isnull=True).first()
    student = User.objects.create_user("stu@demo.edu", "Str0ng-pass!", role="STUDENT", institution=demo["institution"], batch=batch)
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id), "time_limit_s": 20}, format="json")
    version = GenerationJob.objects.get(pk=r.data["id"]).result_version
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_client.post(f"/api/v1/versions/{version.id}/publish/", {"effective_from": str(demo["term"].start_date)},
                                 format="json").status_code == 201
    return {**demo, "version": version, "batch": batch, "student": student}


def future_session(client, batch, kind="LECTURE"):
    start = dt.date.today() + dt.timedelta(days=1)
    data = client.get(f"/api/v1/effective-schedule/?batch={batch.id}&from={start}&to={start + dt.timedelta(days=6)}").data
    return next(s for s in data["sessions"] if s["kind"] == kind and not s["elective_group"])


def test_publish_notifies_and_effective_schedule_follows_calendar(live, admin_client):
    assert Notification.objects.filter(recipient=live["student"], kind="PUBLISHED").exists()
    s = future_session(admin_client, live["batch"])
    day = dt.date.fromisoformat(s["date"])
    CalendarException.objects.create(institution=live["institution"], term=live["term"], date=day, kind="HOLIDAY", name="Festival")
    data = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day}&to={day}").data
    assert data["sessions"] == [] and data["holidays"][0]["name"] == "Festival"
    week = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day + dt.timedelta(days=1)}"
                            f"&to={day + dt.timedelta(days=7)}").data["sessions"]
    follow = next(x["weekday"] for x in week if x["weekday"] != day.isoweekday())  # a weekday this batch has classes on
    CalendarException.objects.filter(date=day).update(kind="FOLLOWS_WEEKDAY", follows_weekday=follow)
    swapped = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day}&to={day}").data["sessions"]
    expected = {(x["entry"], x["start_min"]) for x in week if x["weekday"] == follow}
    assert swapped and all(x["weekday"] == follow for x in swapped)
    assert {(x["entry"], x["start_min"]) for x in swapped} == expected


def test_emergency_substitution_end_to_end(live, admin_client, django_capture_on_commit_callbacks):
    s = future_session(admin_client, live["batch"])
    day = dt.date.fromisoformat(s["date"])
    absent = s["faculty"][0]["id"]
    leave = admin_client.post("/api/v1/leave-requests/", {"faculty": absent, "start_date": str(day), "end_date": str(day),
                                                          "reason": "Medical"}, format="json")
    assert leave.status_code == 201 and leave.data["status"] == "APPROVED" and leave.data["source"] == "EMERGENCY"
    affected = admin_client.get(f"/api/v1/leave-requests/{leave.data['id']}/affected/").data
    assert any(a["entry"] == s["entry"] for a in affected) and not any(a["resolved"] for a in affected)

    sugg = admin_client.get(f"/api/v1/substitutions/suggest/?entry={s['entry']}&date={day}").data["candidates"]
    assert absent not in {c["faculty"] for c in sugg}
    eligible = [c for c in sugg if c["eligible"]]
    busy = next((c for c in sugg if "teaching another class at this time" in c["blockers"]), None)
    assert eligible and eligible == sorted(eligible, key=lambda c: -c["score"])
    links_before = list(EntryFaculty.objects.filter(entry_id=s["entry"]).values_list("faculty_id", flat=True))
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/api/v1/overrides/", {"entry": s["entry"], "date": str(day), "kind": "SUBSTITUTE",
                                                     "substitute_faculty": eligible[0]["faculty"], "leave": leave.data["id"],
                                                     "reason": "Medical leave"}, format="json")
    assert r.status_code == 201, r.data
    assert list(EntryFaculty.objects.filter(entry_id=s["entry"]).values_list("faculty_id", flat=True)) == links_before
    eff = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day}&to={day}").data["sessions"]
    changed = next(x for x in eff if x["entry"] == s["entry"])
    assert changed["status"] == "SUBSTITUTED" and changed["faculty"][0]["id"] == eligible[0]["faculty"]
    covered = admin_client.get(f"/api/v1/effective-schedule/?faculty={absent}&from={day}&to={day}").data["sessions"]
    assert next(x for x in covered if x["entry"] == s["entry"])["status"] == "COVERED"
    assert Notification.objects.filter(recipient=live["student"], kind="SUBSTITUTION").exists()
    assert all(a["resolved"] for a in admin_client.get(f"/api/v1/leave-requests/{leave.data['id']}/affected/").data
               if a["entry"] == s["entry"])
    dup = admin_client.post("/api/v1/overrides/", {"entry": s["entry"], "date": str(day), "kind": "CANCEL"}, format="json")
    assert dup.status_code == 409
    assert admin_client.post(f"/api/v1/overrides/{r.data['id']}/revoke/").status_code == 200
    eff = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day}&to={day}").data["sessions"]
    assert next(x for x in eff if x["entry"] == s["entry"])["status"] is None
    # With the class back to normal, a teacher who is busy at that time (flagged by the suggestions) must be
    # rejected by the shared validator. Whether such a teacher exists depends on the generated timetable.
    if busy:
        clash = admin_client.post("/api/v1/overrides/", {"entry": s["entry"], "date": str(day), "kind": "SUBSTITUTE",
                                                         "substitute_faculty": busy["faculty"]}, format="json")
        assert clash.status_code == 422, clash.data
        assert any("double-booked" in v for v in clash.data["violations"])


def test_room_change_move_and_cancel(live, admin_client):
    s = future_session(admin_client, live["batch"])
    day = dt.date.fromisoformat(s["date"])
    rooms = admin_client.get(f"/api/v1/substitutions/free-rooms/?entry={s['entry']}&date={day}").data
    assert rooms and s["room"] not in {r["id"] for r in rooms}
    busy_room = next((x["room"] for x in admin_client.get(f"/api/v1/effective-schedule/?from={day}&to={day}").data["sessions"]
                      if x["room"] and x["room"] != s["room"] and x["start_min"] < s["end_min"] and s["start_min"] < x["end_min"]), None)
    if busy_room:
        bad = admin_client.post("/api/v1/overrides/", {"entry": s["entry"], "date": str(day), "kind": "ROOM_CHANGE",
                                                       "new_room": busy_room}, format="json")
        assert bad.status_code == 422 and bad.data["violations"]
    slots = []
    for offset in range(1, 8):  # first later day where the course does not already meet and slots are free
        target = day + dt.timedelta(days=offset)
        r = admin_client.get(f"/api/v1/substitutions/free-slots/?entry={s['entry']}&date={day}&target_date={target}")
        if r.status_code == 200 and r.data:
            slots = r.data
            break
    assert slots, "expected at least one free slot within a week"
    mv = admin_client.post("/api/v1/overrides/", {"entry": s["entry"], "date": str(day), "kind": "MOVE", "new_date": str(target),
                                                  "new_start_min": slots[0]["start_min"],
                                                  "new_room": (slots[0]["room"] or {}).get("id")}, format="json")
    assert mv.status_code == 201, mv.data
    eff = admin_client.get(f"/api/v1/effective-schedule/?batch={live['batch'].id}&from={day}&to={target}").data["sessions"]
    assert next(x for x in eff if x["entry"] == s["entry"] and x["date"] == str(day))["status"] == "MOVED_AWAY"
    assert any(x["entry"] == s["entry"] and x["date"] == str(target) and x["start_min"] == slots[0]["start_min"] for x in eff)
    other = future_session(admin_client, live["batch"], kind="LAB")
    assert admin_client.post("/api/v1/overrides/", {"entry": other["entry"], "date": other["date"], "kind": "CANCEL"},
                             format="json").status_code == 201
    assert SessionOverride.objects.filter(status="ACTIVE").count() == 2


def test_leave_requests_portals_and_self_availability(live, admin_client):
    fac = Faculty.objects.filter(institution=live["institution"], assignments__isnull=False).first()
    user = User.objects.create_user("fac@demo.edu", "Str0ng-pass!", role="FACULTY", institution=live["institution"])
    fac.user = user
    fac.save()
    fc = client_for(user)
    day = dt.date.today() + dt.timedelta(days=2)
    r = fc.post("/api/v1/leave-requests/", {"start_date": str(day), "end_date": str(day), "reason": "Conference",
                                            "faculty": str(Faculty.objects.exclude(pk=fac.pk).first().id)}, format="json")
    assert r.status_code == 201 and r.data["status"] == "PENDING" and r.data["faculty"] == fac.id
    assert fc.post(f"/api/v1/leave-requests/{r.data['id']}/approve/").status_code == 403
    assert admin_client.post(f"/api/v1/leave-requests/{r.data['id']}/approve/", {"note": "ok"}, format="json").data["status"] == "APPROVED"
    assert Notification.objects.filter(recipient=user, kind="LEAVE").exists()
    summary = fc.get("/api/v1/me/summary/").data
    assert summary["week_load"]["periods"] >= 0 and "today" in summary and summary["unread"] >= 1
    assert fc.get("/api/v1/me/schedule/").data["sessions"]
    other = Faculty.objects.exclude(pk=fac.pk).first()
    av = fc.post("/api/v1/faculty-availability/", {"faculty": str(other.id), "weekday": 2, "start_min": 600, "end_min": 660,
                                                   "kind": "AVOID"}, format="json")
    assert av.status_code == 201 and str(av.data["faculty"]) == str(fac.id)
    assert len(fc.get("/api/v1/faculty-availability/").data["results"]) == fac.availability.count()
    sc = client_for(live["student"])
    assert sc.post("/api/v1/faculty-availability/", {"faculty": str(fac.id), "weekday": 2, "start_min": 600, "end_min": 660},
                   format="json").status_code == 403
    mine = sc.get("/api/v1/me/schedule/").data["sessions"]
    assert mine and all(any(b["id"] in {str(live["batch"].id), *map(str, live["batch"].subgroups.values_list("id", flat=True))}
                            for b in s["batches"]) for s in mine)
    assert sc.get("/api/v1/me/electives/").data[0]["options"]
    n = sc.get("/api/v1/notifications/?unread=1").data["count"]
    assert n >= 1 and sc.post("/api/v1/notifications/read-all/").data["updated"] == n
    assert sc.get("/api/v1/notifications/unread-count/").data["count"] == 0
    assert APIClient().get("/api/v1/me/schedule/").status_code == 401
