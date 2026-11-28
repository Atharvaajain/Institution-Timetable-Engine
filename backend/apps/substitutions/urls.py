from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.notifications.views import NotificationViewSet

from . import views

router = DefaultRouter()
router.register("leave-requests", views.LeaveViewSet, basename="leave")
router.register("overrides", views.OverrideViewSet, basename="override")
router.register("notifications", NotificationViewSet, basename="notification")
urlpatterns = [
    path("substitutions/<str:tool>/", views.SubstitutionToolsView.as_view()),
    path("effective-schedule/", views.EffectiveScheduleView.as_view()),
    path("me/schedule/", views.MyScheduleView.as_view()),
    path("me/summary/", views.MySummaryView.as_view()),
    path("me/electives/", views.MyElectivesView.as_view()),
] + router.urls
