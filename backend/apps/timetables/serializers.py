from django.conf import settings
from rest_framework import serializers

from apps.tenancy.api import TenantSerializer

from .models import GenerationJob, Publication, Timetable, TimetableEntry, TimetableVersion


class TimetableSerializer(TenantSerializer):
    class Meta:
        model = Timetable
        fields = ["id", "term", "name", "created_at"]


class VersionSerializer(serializers.ModelSerializer):
    entry_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = TimetableVersion
        fields = ["id", "timetable", "number", "status", "source", "parent", "revision", "validation", "content_hash",
                  "notes", "created_by", "created_at", "published_at", "published_by", "entry_count"]
        read_only_fields = fields


class EntrySerializer(serializers.ModelSerializer):
    room_code = serializers.CharField(source="room.code", default=None, read_only=True)
    course_code = serializers.CharField(source="course.code", read_only=True)
    course_name = serializers.CharField(source="course.name", read_only=True)
    batches = serializers.SerializerMethodField()
    faculty = serializers.SerializerMethodField()

    class Meta:
        model = TimetableEntry
        fields = ["id", "assignment", "course", "course_code", "course_name", "kind", "label", "elective_group", "room",
                  "room_code", "shift", "weekday", "start_min", "end_min", "first_period", "period_count", "is_locked",
                  "batches", "faculty"]

    def get_batches(self, obj):
        return [{"id": str(x.batch_id), "name": x.batch.name} for x in obj.batch_links.all()]

    def get_faculty(self, obj):
        return [{"id": str(x.faculty_id), "name": x.faculty.full_name} for x in obj.faculty_links.all()]


class PublicationSerializer(serializers.ModelSerializer):
    version_number = serializers.IntegerField(source="version.number", read_only=True)
    published_by_email = serializers.EmailField(source="published_by.email", default=None, read_only=True)

    class Meta:
        model = Publication
        fields = ["id", "timetable", "version", "version_number", "effective_from", "published_by",
                  "published_by_email", "note", "created_at"]


class GenerationJobSerializer(TenantSerializer):
    time_limit_s = serializers.IntegerField(write_only=True, required=False, min_value=5)
    weights = serializers.ChoiceField(write_only=True, required=False, choices=["balanced", "student", "faculty"])
    seed = serializers.IntegerField(write_only=True, required=False, min_value=0)

    class Meta:
        model = GenerationJob
        fields = ["id", "term", "timetable", "base_version", "status", "params", "progress", "preflight", "result",
                  "diagnosis", "error", "result_version", "cancel_requested", "requested_by", "started_at",
                  "finished_at", "created_at", "time_limit_s", "weights", "seed"]
        read_only_fields = ["status", "params", "progress", "preflight", "result", "diagnosis", "error", "result_version",
                            "cancel_requested", "requested_by", "started_at", "finished_at", "created_at"]

    def validate(self, attrs):
        term, tt, base = attrs["term"], attrs.get("timetable"), attrs.get("base_version")
        if tt and tt.term_id != term.id:
            raise serializers.ValidationError({"timetable": "Timetable belongs to another term."})
        if base and base.timetable.term_id != term.id:
            raise serializers.ValidationError({"base_version": "Base version belongs to another term."})
        if base and not tt:
            attrs["timetable"] = base.timetable
        attrs["params"] = {"time_limit_s": min(attrs.pop("time_limit_s", 60), settings.SOLVER_MAX_SECONDS),
                           "weights": attrs.pop("weights", "balanced"), "seed": attrs.pop("seed", 0)}
        return attrs
