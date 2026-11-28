from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("ai/setup-drafts", views.SetupDraftViewSet, basename="setup-draft")
urlpatterns = [
    path("ai/status/", views.StatusView.as_view()),
    path("ai/chat/", views.ChatView.as_view()),
    path("ai/tools/<str:name>/", views.ToolView.as_view()),
] + router.urls
