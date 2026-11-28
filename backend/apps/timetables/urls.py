from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("timetables", views.TimetableViewSet, basename="timetable")
router.register("versions", views.VersionViewSet, basename="version")
router.register("publications", views.PublicationViewSet, basename="publication")
router.register("generation-jobs", views.GenerationJobViewSet, basename="generation-job")
urlpatterns = [path("preflight/", views.PreflightView.as_view())] + router.urls
