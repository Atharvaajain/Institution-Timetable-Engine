import os

from django.conf import settings
from django.contrib import admin
from django.http import Http404, HttpResponse
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


def spa(_request):
    """Serve the built React app for client-side routes (production single-origin deployment)."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend is not built.")
    resp = HttpResponse(index.read_bytes(), content_type="text/html")
    resp["Content-Security-Policy"] = settings.CONTENT_SECURITY_POLICY
    return resp


urlpatterns = [
    path(os.environ.get("DJANGO_ADMIN_URL", "admin/"), admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.academics.urls")),
    path("api/v1/", include("apps.timetables.urls")),
    path("api/v1/", include("apps.substitutions.urls")),
    path("api/v1/", include("apps.ai.urls")),
    path("api/v1/", include("apps.reports.urls")),
]
urlpatterns.append(re_path(r"^(?!api/|static/|admin/).*$", spa))
handler404 = "config.health.api_404"
handler500 = "config.health.server_error"
