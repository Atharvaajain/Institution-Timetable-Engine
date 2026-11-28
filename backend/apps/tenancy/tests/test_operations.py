"""Production operations: health endpoint, JSON errors, startup job recovery."""

from django.core.management import call_command
from django.test import Client, override_settings

from apps.timetables.models import GenerationJob


def test_health_answers_any_host_and_reports_dependencies(db):
    r = Client().get("/api/health/", HTTP_HOST="10.0.0.12:8000")  # platform probes use internal addresses
    assert r.status_code == 200 and r.json()["database"] == "ok"
    with override_settings(CELERY_TASK_ALWAYS_EAGER=False, REDIS_URL="redis://127.0.0.1:1/0"):
        r = Client().get("/api/health/")
    assert r.status_code == 503 and r.json()["redis"] == "unavailable"


def test_unknown_api_routes_return_json_404(db):
    r = Client().get("/api/v1/does-not-exist/")
    assert r.status_code == 404 and r.json() == {"detail": "Not found."}


def test_startup_recovers_interrupted_generation_jobs(demo):
    from config.celery import app as celery_app

    celery_app.conf.task_always_eager = True
    running = GenerationJob.objects.create(institution=demo["institution"], term=demo["term"], status="RUNNING")
    queued = GenerationJob.objects.create(institution=demo["institution"], term=demo["term"], params={"time_limit_s": 10})
    call_command("recover_generation_jobs")
    running.refresh_from_db()
    queued.refresh_from_db()
    assert running.status == "FAILED" and "restart" in running.error
    assert queued.status == "SUCCEEDED"  # re-queued and executed
