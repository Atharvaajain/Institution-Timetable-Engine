import pytest

from apps.academics.models import Batch, RoomUnavailability
from apps.timetables.models import GenerationJob
from config.celery import app as celery_app


@pytest.fixture(autouse=True)
def eager():
    celery_app.conf.task_always_eager = True


def test_closed_room_is_respected_by_generation_free_rooms_and_editing(demo, admin_client, django_capture_on_commit_callbacks):
    batch = Batch.objects.filter(term=demo["term"], parent__isnull=True).first()
    home = batch.home_room
    r = admin_client.post("/api/v1/room-unavailability/", {"room": str(home.id), "weekday": 1, "start_min": 0, "end_min": 1440,
                                                           "note": "Maintenance"}, format="json")
    assert r.status_code == 201
    assert admin_client.post("/api/v1/room-unavailability/", {"room": str(home.id), "weekday": 2, "start_min": 600,
                                                              "end_min": 540}, format="json").status_code == 400
    with django_capture_on_commit_callbacks(execute=True):
        job = admin_client.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id), "time_limit_s": 20}, format="json")
    version = GenerationJob.objects.get(pk=job.data["id"]).result_version
    assert version is not None
    assert not version.entries.filter(room=home, weekday=1).exists()  # never scheduled while closed
    entry = version.entries.filter(room=home).exclude(weekday=1).first()
    free = admin_client.get(f"/api/v1/versions/{version.id}/free-rooms/?weekday=1&start_min={entry.start_min}"
                            f"&end_min={entry.end_min}").data
    assert str(home.id) not in {x["id"] for x in free}
    targets = admin_client.get(f"/api/v1/versions/{version.id}/drop-targets/?entry={entry.id}").data["targets"]
    monday = [t for t in targets if t["weekday"] == 1]
    assert monday and all(t["status"] in ("room", "blocked") for t in monday)
    assert any("unavailable" in reason for t in monday for reason in t["reasons"])
    blocked = [t for t in monday if t["status"] == "blocked" and any("unavailable" in x for x in t["reasons"])]
    if blocked:  # a closed room with no free alternative at that time must reject the move
        t = blocked[0]
        moved = admin_client.post(f"/api/v1/versions/{version.id}/changesets/", {"base_revision": version.revision, "ops": [
            {"op": "move", "entry": str(entry.id), "weekday": 1, "start_min": t["start_min"]}]}, format="json")
        assert moved.status_code == 422
    assert RoomUnavailability.objects.filter(room=home).count() == 1
