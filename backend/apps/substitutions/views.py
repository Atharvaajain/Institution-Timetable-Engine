import datetime as dt
from zoneinfo import ZoneInfo

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Faculty, Room
from apps.accounts.models import Role
from apps.notifications.models import Notification
from apps.tenancy.api import IsAdmin, IsMember, TenantSerializer

from . import services
from .effective import effective_schedule, holidays
from .models import LeaveRequest, SessionOverride


def parse_date(value, name, default=None):
    if not value:
        if default is not None:
            return default
        raise ValidationError({name: "Required (YYYY-MM-DD)."})
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValidationError({name: "Use YYYY-MM-DD."}) from exc


def institution_now(user) -> dt.datetime:
    """Current time in the institution's own time zone (the server runs in UTC)."""
    try:
        return timezone.localtime(timezone=ZoneInfo(user.institution.timezone))
    except Exception:  # noqa: BLE001 - unknown zone name falls back to server time
        return timezone.localtime()


def handle(fn, *args, **kwargs):
    try:
        return Response(fn(*args, **kwargs))
    except services.SubstitutionError as exc:
        return Response({"detail": exc.detail, "violations": exc.violations}, status=exc.status)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)


class LeaveSerializer(TenantSerializer):
    faculty_name = serializers.CharField(source="faculty.full_name", read_only=True)

    class Meta:
        model = LeaveRequest
        fields = ["id", "faculty", "faculty_name", "start_date", "end_date", "start_min", "end_min", "reason", "status",
                  "source", "review_note", "reviewed_at", "created_at"]
        read_only_fields = ["status", "review_note", "reviewed_at", "created_at"]
        extra_kwargs = {"faculty": {"required": False}}

    def validate(self, attrs):
        if attrs["start_date"] > attrs["end_date"]:
            raise serializers.ValidationError({"end_date": "End date must not be before the start date."})
        s, e = attrs.get("start_min"), attrs.get("end_min")
        if (s is None) != (e is None) or (s is not None and s >= e):
            raise serializers.ValidationError({"end_min": "Give both start and end times (end after start), or neither."})
        return attrs


class LeaveViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Faculty request leave for themselves; admins review requests and record emergency absences."""

    serializer_class = LeaveSerializer
    permission_classes = [IsMember]
    filterset_fields = ["status", "faculty", "source"]

    def get_queryset(self):
        u = self.request.user
        qs = LeaveRequest.objects.filter(institution_id=u.institution_id).select_related("faculty")
        if u.role == Role.ADMIN:
            return qs
        if u.role == Role.FACULTY and hasattr(u, "faculty_profile"):
            return qs.filter(faculty=u.faculty_profile)
        return qs.none()

    def perform_create(self, serializer):
        u = self.request.user
        if u.role == Role.ADMIN:
            if not serializer.validated_data.get("faculty"):
                raise ValidationError({"faculty": "Choose the absent faculty member."})
            serializer.save(institution_id=u.institution_id, requested_by=u, source=LeaveRequest.Source.EMERGENCY,
                            status=LeaveRequest.Status.APPROVED, reviewed_by=u, reviewed_at=timezone.now())
        elif u.role == Role.FACULTY and hasattr(u, "faculty_profile"):
            serializer.save(institution_id=u.institution_id, requested_by=u, faculty=u.faculty_profile,
                            source=LeaveRequest.Source.REQUEST, status=LeaveRequest.Status.PENDING)
        else:
            raise PermissionDenied("Only faculty and administrators can record leave.")

    def _review(self, request, approve):
        if request.user.role != Role.ADMIN:
            raise PermissionDenied()
        leave = self.get_object()
        return handle(lambda: LeaveSerializer(services.review_leave(leave, approve=approve, user=request.user,
                                                                    note=str(request.data.get("note", ""))[:300])).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._review(request, True)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._review(request, False)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        leave = self.get_object()
        if leave.status not in (LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED) or leave.end_date < timezone.localdate():
            raise ValidationError("This leave can no longer be cancelled.")
        leave.status = LeaveRequest.Status.CANCELLED
        leave.save(update_fields=["status", "updated_at"])
        return Response(LeaveSerializer(leave).data)

    @action(detail=True, methods=["get"])
    def affected(self, request, pk=None):
        return handle(services.affected_sessions, self.get_object())


class OverrideSerializer(serializers.ModelSerializer):
    substitute_name = serializers.CharField(source="substitute_faculty.full_name", default=None, read_only=True)
    room_code = serializers.CharField(source="new_room.code", default=None, read_only=True)
    label = serializers.CharField(source="entry.label", read_only=True)

    class Meta:
        model = SessionOverride
        fields = ["id", "entry", "label", "date", "kind", "substitute_faculty", "substitute_name", "new_room", "room_code",
                  "new_date", "new_start_min", "new_end_min", "reason", "leave", "status", "created_at"]


class OverrideViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = OverrideSerializer
    permission_classes = [IsAdmin]
    filterset_fields = {"date": ["exact", "gte", "lte"], "status": ["exact"], "kind": ["exact"], "leave": ["exact"]}

    def get_queryset(self):
        return SessionOverride.objects.filter(institution_id=self.request.user.institution_id).select_related(
            "entry", "substitute_faculty", "new_room")

    def create(self, request):
        d, inst = request.data, request.user.institution_id
        substitute = get_object_or_404(Faculty, pk=d["substitute_faculty"], institution_id=inst, is_active=True) if d.get("substitute_faculty") else None
        room = get_object_or_404(Room, pk=d["new_room"], institution_id=inst, is_active=True) if d.get("new_room") else None
        leave = get_object_or_404(LeaveRequest, pk=d["leave"], institution_id=inst) if d.get("leave") else None
        if d.get("kind") not in SessionOverride.Kind.values:
            raise ValidationError({"kind": f"Choose one of {', '.join(SessionOverride.Kind.values)}."})
        new_start = d.get("new_start_min")
        resp = handle(lambda: OverrideSerializer(services.create_override(
            institution_id=inst, entry_id=d.get("entry"), date=parse_date(d.get("date"), "date"), kind=d["kind"],
            user=request.user, substitute=substitute, new_room=room,
            new_date=parse_date(d.get("new_date"), "new_date", default=False) or None,
            new_start_min=int(new_start) if new_start not in (None, "") else None, reason=str(d.get("reason", ""))[:300],
            leave=leave)).data)
        if resp.status_code == 200:
            resp.status_code = status.HTTP_201_CREATED
        return resp

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        return handle(lambda: OverrideSerializer(services.revoke_override(self.get_object(), request.user)).data)


class SubstitutionToolsView(APIView):
    """GET suggest | free-rooms | free-slots for a class (?entry=&date=[&target_date=])."""

    permission_classes = [IsAdmin]

    def get(self, request, tool):
        p, inst = request.query_params, request.user.institution_id
        entry, date = p.get("entry"), parse_date(p.get("date"), "date")
        if tool == "suggest":
            return handle(services.suggest_substitutes, inst, entry, date)
        if tool == "free-rooms":
            return handle(services.free_rooms, inst, entry, date)
        if tool == "free-slots":
            return handle(services.free_slots, inst, entry, date, parse_date(p.get("target_date"), "target_date", date))
        return Response({"detail": "Unknown tool."}, status=404)


class EffectiveScheduleView(APIView):
    """Effective (date-specific) timetable for a batch, faculty member or room."""

    permission_classes = [IsMember]

    def get(self, request):
        p = request.query_params
        start = parse_date(p.get("from"), "from", institution_now(request.user).date())
        end = parse_date(p.get("to"), "to", start + dt.timedelta(days=6))
        if end < start or (end - start).days > 62:
            raise ValidationError({"to": "Choose a range of at most 62 days."})
        if not any(p.get(k) for k in ("batch", "faculty", "room")) and request.user.role != Role.ADMIN:
            raise ValidationError("Choose a batch, faculty member or room.")
        inst = request.user.institution_id
        return handle(lambda: {"from": start.isoformat(), "to": end.isoformat(),
                               "sessions": effective_schedule(inst, start, end, batch_ids=[p["batch"]] if p.get("batch") else None,
                                                              faculty_id=p.get("faculty"), room_id=p.get("room")),
                               "holidays": holidays(inst, start, end)})


class MyScheduleView(APIView):
    """The signed-in faculty member's or student's effective timetable."""

    permission_classes = [IsMember]

    def get(self, request):
        u, p = request.user, request.query_params
        today = institution_now(u).date()
        start = parse_date(p.get("from"), "from", today - dt.timedelta(days=today.weekday()))
        end = parse_date(p.get("to"), "to", start + dt.timedelta(days=6))
        if end < start or (end - start).days > 62:
            raise ValidationError({"to": "Choose a range of at most 62 days."})
        kwargs = {}
        if u.role == Role.FACULTY and hasattr(u, "faculty_profile"):
            kwargs["faculty_id"] = u.faculty_profile.id
        elif u.role == Role.STUDENT and u.batch_id:
            kwargs["batch_ids"] = [u.batch_id]
        else:
            return Response({"from": start.isoformat(), "to": end.isoformat(), "sessions": [], "holidays": [],
                             "detail": "Your account is not linked to a faculty record or batch."})
        return Response({"from": start.isoformat(), "to": end.isoformat(),
                         "sessions": effective_schedule(u.institution_id, start, end, **kwargs),
                         "holidays": holidays(u.institution_id, start, end)})


class MySummaryView(APIView):
    permission_classes = [IsMember]

    def get(self, request):
        u = request.user
        now = institution_now(u)
        today = now.date()
        minute = now.hour * 60 + now.minute
        out = {"date": today.isoformat(), "unread": Notification.objects.filter(recipient=u, read_at__isnull=True).count()}
        if u.role == Role.FACULTY and hasattr(u, "faculty_profile"):
            fid = u.faculty_profile.id
            sessions = effective_schedule(u.institution_id, today, today + dt.timedelta(days=13), faculty_id=fid)
            out["week_load"] = services.faculty_load(fid, u.institution_id, today - dt.timedelta(days=today.weekday()))
            out["upcoming_substitutions"] = [s for s in sessions if s["status"] == "SUBSTITUTED"
                                             and any(f["id"] == str(fid) for f in s["faculty"])][:10]
            out["pending_leaves"] = LeaveRequest.objects.filter(faculty_id=fid, status="PENDING").count()
        elif u.role == Role.STUDENT and u.batch_id:
            sessions = effective_schedule(u.institution_id, today, today + dt.timedelta(days=13), batch_ids=[u.batch_id])
            out["changes"] = [s for s in sessions if s["status"]][:10]
        else:
            sessions = []
        live = [s for s in sessions if s["status"] not in ("CANCELLED", "MOVED_AWAY", "COVERED")]
        out["today"] = [s for s in sessions if s["date"] == today.isoformat()]
        out["next"] = next((s for s in live if s["date"] > today.isoformat() or (s["date"] == today.isoformat() and s["end_min"] > minute)), None)
        return Response(out)


class MyElectivesView(APIView):
    permission_classes = [IsMember]

    def get(self, request):
        from apps.academics.models import ElectiveGroup

        u = request.user
        if not u.batch_id:
            return Response([])
        batch_ids = [u.batch_id] + ([u.batch.parent_id] if u.batch.parent_id else [])
        groups = ElectiveGroup.objects.filter(batches__in=batch_ids).distinct().prefetch_related("options__course", "options__faculty")
        return Response([{"id": str(g.id), "name": g.name, "options": [
            {"course_code": o.course.code, "course_name": o.course.name, "faculty": [f.full_name for f in o.faculty.all()],
             "sessions_per_week": o.sessions_per_week} for o in g.options.filter(is_active=True)]} for g in groups])
