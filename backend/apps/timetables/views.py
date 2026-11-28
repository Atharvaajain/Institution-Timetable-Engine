from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Term
from apps.tenancy.api import ADMIN, IsAdmin, IsAdminOrReadOnly, TenantViewSet

from . import adapters, services
from .models import GenerationJob, Timetable, TimetableVersion
from .serializers import EntrySerializer, GenerationJobSerializer, TimetableSerializer, VersionSerializer


class TimetableViewSet(TenantViewSet):
    queryset = Timetable.objects.all()
    serializer_class = TimetableSerializer
    filterset_fields = ["term"]


class VersionViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = VersionSerializer
    permission_classes = [IsAdminOrReadOnly]
    filterset_fields = ["timetable", "status", "timetable__term"]

    def get_queryset(self):
        qs = TimetableVersion.objects.filter(institution_id=self.request.user.institution_id).annotate(
            entry_count=Count("entries")).order_by("-created_at")
        if self.request.user.role != ADMIN:
            qs = qs.filter(status=TimetableVersion.Status.PUBLISHED)
        return qs

    @action(detail=True, methods=["get"])
    def entries(self, request, pk=None):
        version = self.get_object()
        qs = adapters.version_entries(version)
        params = request.query_params
        if params.get("batch"):
            qs = qs.filter(batch_links__batch_id=params["batch"])
        if params.get("faculty"):
            qs = qs.filter(faculty_links__faculty_id=params["faculty"])
        if params.get("room"):
            qs = qs.filter(room_id=params["room"])
        if params.get("weekday"):
            qs = qs.filter(weekday=params["weekday"])
        return Response(EntrySerializer(qs.distinct(), many=True).data)

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin])
    def validate(self, request, pk=None):
        version = self.get_object()
        report = services.validate_version(version).to_dict()
        if version.status == TimetableVersion.Status.DRAFT:
            TimetableVersion.objects.filter(pk=version.pk).update(validation=report)
        return Response(report)


class GenerationJobViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                           viewsets.GenericViewSet):
    serializer_class = GenerationJobSerializer
    permission_classes = [IsAdmin]
    filterset_fields = ["term", "status", "timetable"]

    def get_queryset(self):
        return GenerationJob.objects.filter(institution_id=self.request.user.institution_id)

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.start_generation(term=d["term"], user=self.request.user,
                                                        timetable=d.get("timetable"), base_version=d.get("base_version"),
                                                        params=d["params"])

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        job = self.get_object()
        if not job.is_finished:
            GenerationJob.objects.filter(pk=job.pk).update(cancel_requested=True)
            job.refresh_from_db()
        return Response(self.get_serializer(job).data)


class PreflightView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        term = get_object_or_404(Term, pk=request.data.get("term"), institution_id=request.user.institution_id)
        return Response(services.run_preflight(term, request.data.get("weights", "balanced")))
