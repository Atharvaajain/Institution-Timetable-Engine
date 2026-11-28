from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
for prefix, viewset in [
    ("departments", views.DepartmentViewSet), ("programs", views.ProgramViewSet), ("rooms", views.RoomViewSet),
    ("room-unavailability", views.RoomUnavailabilityViewSet),
    ("courses", views.CourseViewSet), ("faculty", views.FacultyViewSet),
    ("faculty-availability", views.FacultyAvailabilityViewSet), ("terms", views.TermViewSet),
    ("shifts", views.ShiftViewSet), ("batches", views.BatchViewSet), ("elective-groups", views.ElectiveGroupViewSet),
    ("assignments", views.TeachingAssignmentViewSet), ("calendar-exceptions", views.CalendarExceptionViewSet),
]:
    router.register(prefix, viewset, basename=prefix)
urlpatterns = router.urls
