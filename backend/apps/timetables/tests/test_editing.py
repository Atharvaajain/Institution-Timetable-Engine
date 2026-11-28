import datetime as dt

import pytest

from apps.timetables.models import GenerationJob, TimetableEntry
from config.celery import app as celery_app


@pytest.fixture
def draft(demo, admin_client, django_capture_on_commit_callbacks):
    celery_app.conf.task_always_eager = True
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/api/v1/generation-jobs/", {"term": str(demo["term"].id), "time_limit_s": 20}, format="json")
    return GenerationJob.objects.get(pk=r.data["id"]).result_version


def change(client, version, ops, revision=None):
    version.refresh_from_db()
    return client.post(f"/api/v1/versions/{version.id}/changesets/",
                       {"ops": ops, "base_revision": revision or version.revision}, format="json")


def test_drop_targets_and_valid_move(draft, admin_client):
    entry = draft.entries.filter(kind="LECTURE", elective_group=None).first()
    data = admin_client.get(f"/api/v1/versions/{draft.id}/drop-targets/?entry={entry.id}").data
    targets = data["targets"]
    assert any(t["current"] for t in targets) and {t["status"] for t in targets} & {"ok", "warning"}
    assert any(t["status"] == "blocked" and t["reasons"] for t in targets)
    target = next(t for t in targets if t["status"] in ("ok", "warning") and not t["current"])
    r = change(admin_client, draft, [{"op": "move", "entry": str(entry.id), "weekday": target["weekday"],
                                      "start_min": target["start_min"]}])
    assert r.status_code == 200, r.data
    entry.refresh_from_db()
    assert (entry.weekday, entry.start_min) == (target["weekday"], target["start_min"]) and r.data["revision"] == 2
    assert r.data["report"]["is_valid"]
    assert admin_client.get(f"/api/v1/versions/{draft.id}/history/").data[0]["revision"] == 2


def test_clashing_and_stale_changes_are_rejected(draft, admin_client):
    entry = draft.entries.filter(kind="LECTURE", elective_group=None).first()
    blocked = next(t for t in admin_client.get(f"/api/v1/versions/{draft.id}/drop-targets/?entry={entry.id}").data["targets"]
                   if t["status"] == "blocked")
    before = (entry.weekday, entry.start_min)
    r = change(admin_client, draft, [{"op": "move", "entry": str(entry.id), "weekday": blocked["weekday"],
                                      "start_min": blocked["start_min"]}])
    assert r.status_code == 422 and r.data["new_violations"]
    entry.refresh_from_db()
    assert (entry.weekday, entry.start_min) == before
    assert change(admin_client, draft, [{"op": "lock", "entry": str(entry.id)}], revision=99).status_code == 409
    bad = change(admin_client, draft, [{"op": "move", "entry": str(entry.id), "weekday": 1, "start_min": 7}])
    assert bad.status_code == 400 and "cannot start there" in bad.data["detail"]


def test_lock_swap_and_room_changes(draft, admin_client):
    batch_entries = list(draft.entries.filter(kind="LECTURE", elective_group=None, batch_links__batch__parent=None)
                         .order_by("weekday", "start_min"))
    a = batch_entries[0]
    b = next(e for e in batch_entries if e.weekday != a.weekday and e.course_id != a.course_id
             and set(e.batch_links.values_list("batch", flat=True)) == set(a.batch_links.values_list("batch", flat=True)))
    assert change(admin_client, draft, [{"op": "lock", "entry": str(a.id)}]).status_code == 200
    locked = change(admin_client, draft, [{"op": "swap", "a": str(a.id), "b": str(b.id)}])
    assert locked.status_code == 400 and "locked" in locked.data["detail"]
    assert change(admin_client, draft, [{"op": "lock", "entry": str(a.id), "locked": False}]).status_code == 200
    r = change(admin_client, draft, [{"op": "swap", "a": str(a.id), "b": str(b.id)}])
    if r.status_code == 200:
        a.refresh_from_db()
        assert (a.weekday, a.start_min) == (b.weekday, b.start_min)
    else:  # the swap may legitimately clash (e.g. faculty busy); it must then be explained
        assert r.status_code == 422 and r.data["new_violations"]
    other = draft.entries.exclude(room=a.room).exclude(room=None).filter(weekday=a.weekday, start_min=a.start_min).first()
    if other:
        clash = change(admin_client, draft, [{"op": "room", "entry": str(a.id), "room": str(other.room_id)}])
        assert clash.status_code == 422
    free = admin_client.get(f"/api/v1/versions/{draft.id}/free-rooms/?entry={a.id}&weekday={a.weekday}"
                            f"&start_min={a.start_min}&end_min={a.end_min}").data
    assert free and change(admin_client, draft, [{"op": "room", "entry": str(a.id), "room": free[0]["id"]}]).status_code == 200


def test_publish_rollback_clone_and_diff(draft, admin_client, demo):
    entry = draft.entries.filter(kind="LECTURE", elective_group=None).first()
    snapshot = {"assignment": str(entry.assignment_id), "weekday": entry.weekday, "start_min": entry.start_min,
                "room": str(entry.room_id)}
    assert change(admin_client, draft, [{"op": "remove", "entry": str(entry.id)}]).status_code == 200
    term = demo["term"]
    r = admin_client.post(f"/api/v1/versions/{draft.id}/publish/", {"effective_from": str(term.start_date)}, format="json")
    assert r.status_code == 422 and r.data["counts"]["INCOMPLETE"] == 1
    assert change(admin_client, draft, [{"op": "add", **snapshot}]).status_code == 200
    out = admin_client.post(f"/api/v1/versions/{draft.id}/publish/", {"effective_from": str(term.start_date)}, format="json")
    assert out.status_code == 201, out.data
    draft.refresh_from_db()
    assert draft.status == "PUBLISHED" and draft.content_hash
    assert change(admin_client, draft, [{"op": "lock", "entry": str(draft.entries.first().id)}]).status_code == 409
    outside = admin_client.post(f"/api/v1/versions/{draft.id}/publish/",
                                {"effective_from": str(term.end_date + dt.timedelta(days=1))}, format="json")
    assert outside.status_code == 422
    v2 = admin_client.post(f"/api/v1/versions/{draft.id}/clone/").data
    assert v2["status"] == "DRAFT" and v2["source"] == "RESTORED" and v2["entry_count"] == draft.entries.count()
    moved = TimetableEntry.objects.filter(version_id=v2["id"], kind="LECTURE", elective_group=None).first()
    tgt = next(t for t in admin_client.get(f"/api/v1/versions/{v2['id']}/drop-targets/?entry={moved.id}").data["targets"]
               if t["status"] == "ok" and not t["current"])
    admin_client.post(f"/api/v1/versions/{v2['id']}/changesets/", {"base_revision": 1, "ops": [
        {"op": "move", "entry": str(moved.id), "weekday": tgt["weekday"], "start_min": tgt["start_min"]}]}, format="json")
    changes = admin_client.get(f"/api/v1/versions/{v2['id']}/diff/").data["changes"]
    assert len(changes) == 1 and changes[0]["type"] == "changed"
    today = dt.date.today()
    admin_client.post(f"/api/v1/versions/{v2['id']}/publish/", {"effective_from": str(today)}, format="json")
    active = admin_client.get("/api/v1/publications/active/").data
    assert str(active[0]["version"]) == str(v2["id"])
    rollback = admin_client.post(f"/api/v1/versions/{draft.id}/publish/", {"effective_from": str(today), "note": "rollback"},
                                 format="json")
    assert rollback.status_code == 201
    assert str(admin_client.get("/api/v1/publications/active/").data[0]["version"]) == str(draft.id)
    assert admin_client.delete(f"/api/v1/versions/{draft.id}/").status_code == 400
