import datetime as dt

from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Batch, Term
from apps.tenancy.api import ADMIN, IsAdmin, IsAdminOrReadOnly, TenantViewSet

from . import adapters, editing, services
from .models import GenerationJob, Publication, Timetable, TimetableChange, TimetableVersion
from .serializers import (
    EntrySerializer,
    GenerationJobSerializer,
    PublicationSerializer,
    TimetableSerializer,
    VersionSerializer,
)


def _date(value, field):
    if not value:
        return timezone.localdate()
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValidationError({field: "Use YYYY-MM-DD."}) from exc


def _int(params, name):
    try:
        return int(params[name])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError({name: "A whole number is required."}) from exc


class TimetableViewSet(TenantViewSet):
    queryset = Timetable.objects.all()
    serializer_class = TimetableSerializer
    filterset_fields = ["term"]


class VersionViewSet(mixins.DestroyModelMixin, viewsets.ReadOnlyModelViewSet):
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
        if params.get("batch"):  # a batch sees its own, its sub-groups' and its parent's classes
            batch = Batch.objects.filter(pk=params["batch"], institution_id=request.user.institution_id).first()
            ids = {batch.pk, batch.parent_id, *batch.subgroups.values_list("pk", flat=True)} - {None} if batch else set()
            qs = qs.filter(batch_links__batch_id__in=ids)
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

    def perform_destroy(self, instance):
        if instance.status == TimetableVersion.Status.PUBLISHED or instance.publications.exists():
            raise ValidationError("Published versions are permanent records and cannot be deleted.")
        instance.delete()

    def _edit(self, fn, *args, **kwargs):
        try:
            return Response(fn(*args, **kwargs))
        except editing.EditError as exc:
            return Response({"detail": exc.detail, **(exc.report or {})}, status=exc.status)

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin])
    def changesets(self, request, pk=None):
        """Apply editor operations atomically: move, swap, room, lock, faculty, add, remove."""
        version = self.get_object()
        ops = request.data.get("ops")
        if not isinstance(ops, list):
            raise ValidationError({"ops": "A list of operations is required."})
        return self._edit(editing.apply_changeset, version, ops, base_revision=_int(request.data, "base_revision"),
                          user=request.user, dry_run=bool(request.data.get("dry_run")))

    @action(detail=True, methods=["get"], url_path="drop-targets", permission_classes=[IsAdmin])
    def drop_targets(self, request, pk=None):
        return self._edit(editing.drop_targets, self.get_object(), request.query_params.get("entry", ""))

    @action(detail=True, methods=["get"], url_path="free-rooms", permission_classes=[IsAdmin])
    def free_rooms(self, request, pk=None):
        version = self.get_object()
        problem, sessions, _ = editing.load(version)
        p = request.query_params
        entry = sessions.get(p.get("entry", ""))
        req = problem.requirements.get(entry.requirement_id) if entry else None
        return Response(editing.free_rooms(problem, list(sessions.values()), _int(p, "weekday"), _int(p, "start_min"),
                                           _int(p, "end_min"), req, exclude={entry.id} if entry else ()))

    @action(detail=True, methods=["get"])
    def diff(self, request, pk=None):
        version = self.get_object()
        other_id = request.query_params.get("against") or version.parent_id
        if not other_id:
            raise ValidationError({"against": "Choose a version to compare with."})
        other = get_object_or_404(self.get_queryset(), pk=other_id)
        return Response(editing.diff(other, version))

    @action(detail=True, methods=["get"], permission_classes=[IsAdmin])
    def history(self, request, pk=None):
        changes = TimetableChange.objects.filter(version=self.get_object()).select_related("user")[:200]
        return Response([{"revision": c.revision, "ops": c.ops, "user": c.user.email if c.user else None,
                          "created_at": c.created_at} for c in changes])

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin])
    def publish(self, request, pk=None):
        """Publish a draft, or re-activate an earlier published version (rollback) from a date."""
        version = self.get_object()
        try:
            pub = services.publish(version, effective_from=_date(request.data.get("effective_from"), "effective_from"),
                                   user=request.user, note=str(request.data.get("note", ""))[:300])
        except services.PublishError as exc:
            return Response({"detail": exc.detail, **(exc.report or {})}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        return Response(PublicationSerializer(pub).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin])
    def clone(self, request, pk=None):
        new = services.clone(self.get_object(), user=request.user, notes=str(request.data.get("notes", ""))[:300])
        return Response(VersionSerializer(self.get_queryset().get(pk=new.pk)).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin])
    def archive(self, request, pk=None):
        version = self.get_object()
        if version.status != TimetableVersion.Status.DRAFT:
            raise ValidationError("Only drafts can be archived.")
        TimetableVersion.objects.filter(pk=version.pk).update(status=TimetableVersion.Status.ARCHIVED)
        return Response(VersionSerializer(self.get_queryset().get(pk=version.pk)).data)


class PublicationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PublicationSerializer
    filterset_fields = ["timetable", "version"]

    def get_queryset(self):
        from apps.tenancy.api import is_member
        if not is_member(self.request.user):
            return Publication.objects.none()
        return Publication.objects.filter(institution_id=self.request.user.institution_id)

    @action(detail=False, methods=["get"])
    def active(self, request):
        """The publication in force on ?date= (default today) for each timetable."""
        on = _date(request.query_params.get("date"), "date")
        out = []
        for tt in Timetable.objects.filter(institution_id=request.user.institution_id, term__start_date__lte=on,
                                           term__end_date__gte=on):
            pub = services.active_publication(tt, on)
            if pub:
                out.append({**PublicationSerializer(pub).data, "timetable_name": tt.name, "version_number": pub.version.number})
        return Response(out)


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
