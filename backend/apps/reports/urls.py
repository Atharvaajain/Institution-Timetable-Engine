from django.urls import path

from . import views

urlpatterns = [
    path("reports/<str:kind>/", views.ReportView.as_view()),
    path("exports/timetable/", views.TimetableExportView.as_view()),
    path("exports/schedule.ics", views.ScheduleIcsView.as_view()),
    path("me/calendar-token/", views.CalendarTokenView.as_view()),
    path("calendar/<uuid:token>.ics", views.CalendarFeedView.as_view()),
]
