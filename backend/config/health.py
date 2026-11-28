"""Health endpoint and production error responses.

/api/health/ is answered by middleware placed before SecurityMiddleware, so platform health probes work over plain
HTTP inside the platform network and regardless of the Host header they send. It reports 503 when the database or
Redis is unreachable, so the platform can restart or stop routing to an unhealthy instance.
"""

import logging

from django.conf import settings
from django.db import connection
from django.http import JsonResponse

log = logging.getLogger(__name__)


def check() -> tuple[bool, dict]:
    status = {}
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        status["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means unhealthy
        log.error("Health check: database unavailable: %s", exc)
        status["database"] = "unavailable"
    if not settings.CELERY_TASK_ALWAYS_EAGER:
        try:
            import redis

            redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2).ping()
            status["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            log.error("Health check: redis unavailable: %s", exc)
            status["redis"] = "unavailable"
    return all(v == "ok" for v in status.values()), status


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/api/health/":
            ok, status = check()
            return JsonResponse({"status": "ok" if ok else "unavailable", **status}, status=200 if ok else 503)
        return self.get_response(request)


def api_404(request, exception=None):
    return JsonResponse({"detail": "Not found."}, status=404)


def server_error(request):
    """JSON for API clients, a minimal page for browsers; details are only in the server log."""
    if request.path.startswith("/api/"):
        return JsonResponse({"detail": "Something went wrong on our side. The error has been logged."}, status=500)
    return JsonResponse({"detail": "Internal server error."}, status=500)
