from django.db.models import Count
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.tenancy.api import ADMIN, FACULTY, IsAdmin, IsMember, TenantViewSet
from timetable_core import timegrid

from . import models as m
from . import serializers as s


class DepartmentViewSet(TenantViewSet):
    queryset = m.Department.objects.all()
    serializer_class = s.DepartmentSerializer
    filterset_fields = ["parent"]
    search_fields = ["name", "code"]


class ProgramViewSet(TenantViewSet):
    queryset = m.Program.objects.all()
    serializer_class = s.ProgramSerializer
    filterset_fields = ["department"]
    search_fields = ["name", "code"]


class RoomViewSet(TenantViewSet):
    queryset = m.Room.objects.all()
    serializer_class = s.RoomSerializer
    filterset_fields = ["room_type", "department", "is_active", "building"]
    search_fields = ["name", "code", "building"]
    ordering_fields = ["code", "capacity", "name"]


class RoomUnavailabilityViewSet(TenantViewSet):
    queryset = m.RoomUnavailability.objects.all()
    serializer_class = s.RoomUnavailabilitySerializer
    filterset_fields = ["room", "weekday"]


class CourseViewSet(TenantViewSet):
    queryset = m.Course.objects.all()
    serializer_class = s.CourseSerializer
    filterset_fields = ["department", "is_active"]
    search_fields = ["name", "code"]


class FacultyViewSet(TenantViewSet):
    queryset = m.Faculty.objects.prefetch_related("qualified_courses")
    serializer_class = s.FacultySerializer
    filterset_fields = ["department", "is_active"]
    search_fields = ["full_name", "employee_code", "email"]


class FacultyAvailabilityViewSet(TenantViewSet):
    """Admins manage everyone's availability; faculty manage only their own."""

    queryset = m.FacultyAvailability.objects.all()
    serializer_class = s.FacultyAvailabilitySerializer
    filterset_fields = ["faculty", "weekday", "kind"]
    permission_classes = [IsMember]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.role == ADMIN:
            return qs
        if user.role == FACULTY and hasattr(user, "faculty_profile"):
            return qs.filter(faculty=user.faculty_profile)
        return qs.none()

    def perform_create(self, serializer):
        user = self.request.user
        if user.role == ADMIN:
            return super().perform_create(serializer)
        if user.role == FACULTY and hasattr(user, "faculty_profile"):
            return serializer.save(institution_id=user.institution_id, faculty=user.faculty_profile)
        raise PermissionDenied("Only faculty can record availability.")

    def perform_update(self, serializer):
        user = self.request.user
        if user.role == ADMIN:
            return serializer.save()
        return serializer.save(faculty=user.faculty_profile)


class TermViewSet(TenantViewSet):
    queryset = m.Term.objects.all()
    serializer_class = s.TermSerializer

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        term = self.get_object()
        return Response({
            "shifts": term.shifts.count(),
            "batches": term.batches.filter(parent__isnull=True).count(),
            "subgroups": term.batches.filter(parent__isnull=False).count(),
            "assignments": term.assignments.filter(is_active=True).count(),
            "electives": term.elective_groups.count(),
            "weekly_sessions": sum(a.sessions_per_week for a in term.assignments.filter(is_active=True)),
            "assignments_without_faculty": term.assignments.annotate(n=Count("faculty")).filter(n=0).count(),
        })


class ShiftViewSet(TenantViewSet):
    queryset = m.Shift.objects.all()
    serializer_class = s.ShiftSerializer
    filterset_fields = ["term"]

    @action(detail=False, methods=["post"], permission_classes=[IsAdmin])
    def preview(self, request):
        """Compute period times for an unsaved shift configuration (live preview in the editor)."""
        ser = s.ShiftSerializer(data=request.data, context={"request": request})
        ser.fields["term"].required = False
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        core = m.core_shift("preview", d.get("name", ""), d["start_time"], d["period_minutes"], d["periods_per_day"],
                            d["working_days"], d.get("breaks", []), d.get("day_periods", {}))
        return Response({"slots": timegrid.describe(core)})


class BatchViewSet(TenantViewSet):
    queryset = m.Batch.objects.select_related("parent")
    serializer_class = s.BatchSerializer
    filterset_fields = ["term", "parent", "shift", "program", "department"]
    search_fields = ["name", "code"]


class ElectiveGroupViewSet(TenantViewSet):
    queryset = m.ElectiveGroup.objects.prefetch_related("batches")
    serializer_class = s.ElectiveGroupSerializer
    filterset_fields = ["term"]


class TeachingAssignmentViewSet(TenantViewSet):
    queryset = m.TeachingAssignment.objects.select_related("course").prefetch_related("batches", "faculty")
    serializer_class = s.TeachingAssignmentSerializer
    filterset_fields = ["term", "course", "batches", "faculty", "kind", "elective_group", "is_active"]
    search_fields = ["course__code", "course__name"]


class CalendarExceptionViewSet(TenantViewSet):
    queryset = m.CalendarException.objects.all()
    serializer_class = s.CalendarExceptionSerializer
    filterset_fields = ["term", "kind"]
