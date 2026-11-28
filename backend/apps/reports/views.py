import datetime as dt
import uuid

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.substitutions.effective import effective_schedule
from apps.substitutions.views import institution_now, parse_date
from apps.tenancy.api import ADMIN, IsAdmin, IsMember
from apps.timetables import adapters
from apps.timetables import services as tt_services
from apps.timetables.models import Timetable, TimetableVersion
from apps.timetables.serializers import EntrySerializer

from . import exports, services


def resolve_version(request) -> TimetableVersion:
    inst, vid = request.user.institution_id, request.query_params.get("version")
    if vid:
        qs = TimetableVersion.objects.filter(institution_id=inst)
        if request.user.role != ADMIN:
            qs = qs.filter(status=TimetableVersion.Status.PUBLISHED)
        return get_object_or_404(qs.select_related("timetable__term"), pk=vid)
    today = institution_now(request.user).date()
    for tt in Timetable.objects.filter(institution_id=inst, term__start_date__lte=today, term__end_date__gte=today):
        pub = tt_services.active_publication(tt, today)
        if pub:
            return TimetableVersion.objects.select_related("timetable__term").get(pk=pub.version_id)
    raise Http404("No published timetable is in effect today. Choose a version.")


def attachment(content: bytes, filename: str, content_type: str) -> HttpResponse:
    resp = HttpResponse(content, content_type=content_type)
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


class ReportView(APIView):
    permission_classes = [IsAdmin]
    builders = {"room-utilization": services.room_utilization, "faculty-workload": services.faculty_workload,
                "compliance": services.compliance}

    def get(self, request, kind):
        if kind not in self.builders:
            raise Http404
        data = self.builders[kind](resolve_version(request))
        if request.query_params.get("as") == "xlsx" and "rows" in data:
            return attachment(exports.rows_xlsx(kind, data["rows"]), f"{kind}.xlsx",
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return Response(data)


class TimetableExportView(APIView):
    """Weekly timetable of a batch, faculty member or room as PDF or Excel."""

    permission_classes = [IsMember]

    def get(self, request):
        p = request.query_params
        version = resolve_version(request)
        qs = adapters.version_entries(version)
        show, name = "batch", ""
        if p.get("batch"):
            from apps.academics.models import Batch
            b = get_object_or_404(Batch, pk=p["batch"], institution_id=request.user.institution_id)
            qs = qs.filter(batch_links__batch_id__in={b.pk, b.parent_id, *b.subgroups.values_list("pk", flat=True)} - {None})
            name = b.name
        elif p.get("faculty"):
            from apps.academics.models import Faculty
            f = get_object_or_404(Faculty, pk=p["faculty"], institution_id=request.user.institution_id)
            qs, show, name = qs.filter(faculty_links__faculty=f), "faculty", f.full_name
        elif p.get("room"):
            from apps.academics.models import Room
            r = get_object_or_404(Room, pk=p["room"], institution_id=request.user.institution_id)
            qs, show, name = qs.filter(room=r), "room", r.code
        else:
            raise ValidationError("Choose a batch, faculty member or room.")
        entries = EntrySerializer(qs.distinct(), many=True).data
        title = f"{name} — {version.timetable.term.name}"
        safe = "".join(c if c.isalnum() else "-" for c in name).strip("-").lower() or "timetable"
        if p.get("as") == "xlsx":
            return attachment(exports.timetable_xlsx(title, entries, show), f"{safe}.xlsx",
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        subtitle = f"{request.user.institution.name} · version {version.number} ({version.status.lower()}) · generated {dt.date.today()}"
        return attachment(exports.timetable_pdf(title, subtitle, entries, show), f"{safe}.pdf", "application/pdf")


def _own_filters(user) -> dict:
    if user.role == Role.FACULTY and hasattr(user, "faculty_profile"):
        return {"faculty_id": user.faculty_profile.id}
    if user.role == Role.STUDENT and user.batch_id:
        return {"batch_ids": [user.batch_id]}
    return {}


class ScheduleIcsView(APIView):
    """Effective schedule (with substitutions) as an .ics file for the user or a chosen batch/faculty/room."""

    permission_classes = [IsMember]

    def get(self, request):
        p, u = request.query_params, request.user
        start = parse_date(p.get("from"), "from", institution_now(u).date())
        end = parse_date(p.get("to"), "to", start + dt.timedelta(days=60))
        if end < start or (end - start).days > 180:
            raise ValidationError({"to": "Choose a range of at most 180 days."})
        kwargs = ({"batch_ids": [p["batch"]]} if p.get("batch") else {"faculty_id": p["faculty"]} if p.get("faculty")
                  else {"room_id": p["room"]} if p.get("room") else _own_filters(u))
        if not kwargs:
            raise ValidationError("Choose a batch, faculty member or room.")
        sessions = effective_schedule(u.institution_id, start, end, **kwargs)
        return attachment(exports.schedule_ics("Timetable", sessions, u.institution.timezone), "timetable.ics", "text/calendar")


class CalendarTokenView(APIView):
    permission_classes = [IsMember]

    def post(self, request):
        """Create or rotate the secret calendar subscription URL (old URL stops working)."""
        request.user.calendar_token = uuid.uuid4()
        request.user.save(update_fields=["calendar_token"])
        return Response({"path": f"/api/v1/calendar/{request.user.calendar_token}.ics"})


class CalendarFeedView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, token):
        user = User.objects.filter(calendar_token=token, is_active=True, institution__is_active=True).select_related("institution").first()
        filters = _own_filters(user) if user else {}
        if not filters:
            raise Http404
        today = institution_now(user).date()
        sessions = effective_schedule(user.institution_id, today - dt.timedelta(days=7), today + dt.timedelta(days=90), **filters)
        return HttpResponse(exports.schedule_ics(f"{user.institution.name} timetable", sessions, user.institution.timezone),
                            content_type="text/calendar")
