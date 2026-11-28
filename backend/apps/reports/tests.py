import datetime as dt

from rest_framework.test import APIClient

from apps.ai.tests.test_ai import publish_demo


def test_reports_and_exports(demo, admin_client):
    version = publish_demo(demo)
    util = admin_client.get("/api/v1/reports/room-utilization/").data
    assert util["rows"] and 0 < util["average_utilization"] <= 100
    load = admin_client.get(f"/api/v1/reports/faculty-workload/?version={version.id}").data
    assert sum(r["periods"] for r in load["rows"]) == sum(e.period_count * e.faculty_links.count() for e in version.entries.all())
    comp = admin_client.get("/api/v1/reports/compliance/").data
    assert comp["is_valid"] and comp["is_publishable"] and comp["integrity_hash_matches"] is True
    x = admin_client.get("/api/v1/reports/faculty-workload/?as=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    batch = demo["term"].batches.filter(parent=None).first()
    pdf = admin_client.get(f"/api/v1/exports/timetable/?batch={batch.id}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf["Content-Disposition"].endswith('.pdf"')
    assert admin_client.get(f"/api/v1/exports/timetable/?batch={batch.id}&as=xlsx").content[:2] == b"PK"
    ics = admin_client.get(f"/api/v1/exports/schedule.ics?batch={batch.id}&from={dt.date.today()}").content.decode()
    assert ics.startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" in ics and "\r\n" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    path = admin_client.post("/api/v1/me/calendar-token/").data["path"]
    assert APIClient().get(path).status_code == 404  # admins have no personal schedule
    student = demo["admin"].__class__.objects.create_user("s@demo.edu", "Str0ng-pass!", role="STUDENT",
                                                         institution=demo["institution"], batch=batch)
    from conftest import client_for
    sc = client_for(student)
    feed = APIClient().get(sc.post("/api/v1/me/calendar-token/").data["path"])
    assert feed.status_code == 200 and b"BEGIN:VEVENT" in feed.content
    assert APIClient().get("/api/v1/calendar/00000000-0000-0000-0000-000000000000.ics").status_code == 404
    assert sc.get("/api/v1/reports/compliance/").status_code == 403
    assert sc.get(f"/api/v1/exports/timetable/?batch={batch.id}").status_code == 200
