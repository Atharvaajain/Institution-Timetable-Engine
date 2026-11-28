import datetime as dt

import pytest
from django.db import DatabaseError, connections
from rest_framework.test import APIClient

from apps.academics.demo import create_demo_institution
from apps.academics.models import Department, Room
from apps.ai import providers, tools
from apps.timetables import services
from apps.timetables.models import TimetableVersion
from config.celery import app as celery_app
from conftest import client_for

RO = pytest.mark.django_db(transaction=True, databases=["default", "readonly"])


class FakeProvider(providers.Provider):
    name = "fake"

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def chat(self, messages, tools=None, json_mode=False):
        self.calls.append(messages)
        return self.script.pop(0)


@pytest.fixture(autouse=True)
def no_provider():
    providers.set_provider(None)
    yield
    providers.set_provider(None)


def publish_demo(data):
    celery_app.conf.task_always_eager = True
    job = services.start_generation(term=data["term"], user=data["admin"], params={"time_limit_s": 20})
    services.run_generation(str(job.id))
    version = TimetableVersion.objects.filter(timetable__term=data["term"]).first()
    services.publish(version, effective_from=data["term"].start_date, user=data["admin"])
    return version


def test_ai_is_optional(demo, admin_client):
    assert admin_client.get("/api/v1/ai/status/").data["configured"] is False
    assert admin_client.post("/api/v1/ai/chat/", {"question": "Who teaches CSE?"}, format="json").status_code == 503
    r = admin_client.post("/api/v1/ai/setup-drafts/", {"prompt": "We have two departments and ten rooms."}, format="json")
    assert r.status_code == 503 and "manually" in r.data["detail"]


@RO
def test_readonly_role_is_select_only_and_tenant_isolated():
    a = create_demo_institution(n_batches=2)
    b = create_demo_institution(code="other", name="Other", admin_email="o@other.edu", n_batches=2)
    tools.bind(a["institution"].id)
    mine = set(Room.objects.using("readonly").values_list("id", flat=True))
    assert mine == set(Room.objects.filter(institution=a["institution"]).values_list("id", flat=True))
    tools.bind(b["institution"].id)
    assert not mine & set(Room.objects.using("readonly").values_list("id", flat=True))
    with pytest.raises(DatabaseError), connections["readonly"].cursor() as cur:
        cur.execute("UPDATE academics_room SET capacity = 1")
    with pytest.raises(DatabaseError), connections["readonly"].cursor() as cur:
        cur.execute("SELECT password FROM accounts_user")
    with pytest.raises(DatabaseError), connections["readonly"].cursor() as cur:
        cur.execute("DELETE FROM timetables_timetableentry")


@RO
def test_chatbot_uses_readonly_tools_and_cannot_see_other_institutions():
    data = create_demo_institution(n_batches=2)
    other = create_demo_institution(code="other", name="Other", admin_email="o@other.edu", n_batches=2)
    publish_demo(data)
    other["term"].batches.filter(parent=None).update(name="Zeta Exclusive Batch")
    today = dt.date.today()
    fake = FakeProvider([
        {"content": None, "tool_calls": [{"id": "1", "name": "free_rooms", "arguments": {"date": str(today), "start_time": "10:00",
                                                                                         "end_time": "11:00", "room_type": "LAB"}},
                                         {"id": "2", "name": "schedule", "arguments": {"batch": "Zeta Exclusive Batch"}}],
         "raw": {"role": "assistant", "content": None}},
        {"content": "Computer Lab 3 is free.", "tool_calls": []},
    ])
    providers.set_provider(fake)
    client = client_for(data["admin"])
    r = client.post("/api/v1/ai/chat/", {"question": "Which labs are free at 10?"}, format="json")
    assert r.status_code == 200 and r.data["answer"] == "Computer Lab 3 is free."
    assert [c["ok"] for c in r.data["tool_calls"]] == [True, False]  # other institution's batch is invisible
    tool_msgs = [m for m in fake.calls[1] if m["role"] == "tool"]
    assert "free_rooms" in tool_msgs[0]["content"] and "No batch matches" in tool_msgs[1]["content"]
    sched = client.post("/api/v1/ai/tools/schedule/", {"batch": data["term"].batches.filter(parent=None).first().name,
                                                        "date_from": str(data["term"].start_date + dt.timedelta(days=7)),
                                                        "date_to": str(data["term"].start_date + dt.timedelta(days=13))}, format="json")
    assert sched.status_code == 200 and sched.data["classes"]
    assert client.post("/api/v1/ai/tools/drop_tables/", {}, format="json").status_code == 400
    assert TimetableVersion.objects.filter(status="PUBLISHED").count() == 1


def test_setup_assistant_requires_explicit_confirmation(demo, admin_client):
    proposal = {
        "departments": [{"code": "MECH", "name": "Mechanical"}],
        "rooms": [{"code": "W-1", "name": "Workshop", "room_type": "LAB", "capacity": 30, "features": ["lathe"]}],
        "faculty": [{"employee_code": "M01", "full_name": "Dr. Kapoor", "department_code": "MECH"}],
        "courses": [{"code": "ME101", "name": "Workshop Practice", "department_code": "MECH", "lab_hours": 2}],
        "shifts": [{"name": "Evening", "start_time": "14:00", "period_minutes": 60, "periods_per_day": 4, "working_days": [1, 2, 3, 4, 5]}],
        "batches": [{"code": "ME1", "name": "Mech Sem 1", "shift": "Evening", "strength": 30, "department_code": "MECH",
                     "subgroups": [{"code": "ME1-G1", "name": "Mech Sem 1 / G1", "strength": 15}]}],
        "assignments": [{"course_code": "ME101", "kind": "LAB", "batch_codes": ["ME1-G1"], "faculty_codes": ["M01"], "sessions_per_week": 1}],
    }
    providers.set_provider(FakeProvider([{"content": __import__("json").dumps(proposal), "tool_calls": []}]))
    before = Department.objects.count()
    r = admin_client.post("/api/v1/ai/setup-drafts/", {"prompt": "We are adding a mechanical department with a workshop...",
                                                       "term": str(demo["term"].id)}, format="json")
    assert r.status_code == 201 and r.data["validation"]["ok"], r.data["validation"]
    assert r.data["validation"]["created"]["assignments"] == 1 and Department.objects.count() == before  # dry run only
    draft = r.data["id"]
    assert admin_client.post(f"/api/v1/ai/setup-drafts/{draft}/confirm/", {}, format="json").status_code == 400
    ok = admin_client.post(f"/api/v1/ai/setup-drafts/{draft}/confirm/", {"confirm": True}, format="json")
    assert ok.status_code == 200 and ok.data["status"] == "APPLIED" and Department.objects.count() == before + 1
    assert admin_client.post(f"/api/v1/ai/setup-drafts/{draft}/confirm/", {"confirm": True}, format="json").status_code == 400
    bad = admin_client.post("/api/v1/ai/setup-drafts/", {"term": str(demo["term"].id), "proposal": {
        "rooms": [{"code": "X", "name": "X", "capacity": -5}],
        "assignments": [{"course_code": "NOPE", "batch_codes": ["NOPE"], "faculty_codes": ["NOPE"], "sessions_per_week": 2}]}},
        format="json")
    assert bad.status_code == 201 and not bad.data["validation"]["ok"]
    assert {e["section"] for e in bad.data["validation"]["errors"]} >= {"rooms", "assignments"}
    student = demo["admin"].__class__.objects.create_user("s@demo.edu", "Str0ng-pass!", role="STUDENT", institution=demo["institution"])
    assert client_for(student).post("/api/v1/ai/setup-drafts/", {"proposal": {}}, format="json").status_code == 403
    assert APIClient().post("/api/v1/ai/chat/", {"question": "hi"}, format="json").status_code == 401
