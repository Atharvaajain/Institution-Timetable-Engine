from rest_framework import serializers

from apps.tenancy.api import TenantSerializer
from timetable_core import timegrid

from . import models as m


class DepartmentSerializer(TenantSerializer):
    class Meta:
        model = m.Department
        fields = ["id", "name", "code", "parent"]

    def validate_parent(self, parent):
        node = parent
        while node is not None:
            if self.instance and node.pk == self.instance.pk:
                raise serializers.ValidationError("A department cannot be inside itself.")
            node = node.parent
        return parent


class ProgramSerializer(TenantSerializer):
    class Meta:
        model = m.Program
        fields = ["id", "department", "name", "code", "duration_semesters"]


class RoomSerializer(TenantSerializer):
    class Meta:
        model = m.Room
        fields = ["id", "name", "code", "building", "floor", "room_type", "capacity", "features", "department", "is_active"]


class RoomUnavailabilitySerializer(TenantSerializer):
    class Meta:
        model = m.RoomUnavailability
        fields = ["id", "room", "weekday", "start_min", "end_min", "note"]

    def validate(self, attrs):
        start = attrs.get("start_min", getattr(self.instance, "start_min", None))
        end = attrs.get("end_min", getattr(self.instance, "end_min", None))
        if start is not None and end is not None and start >= end:
            raise serializers.ValidationError({"end_min": "End must be after start."})
        return attrs


class CourseSerializer(TenantSerializer):
    class Meta:
        model = m.Course
        fields = ["id", "department", "code", "name", "credits", "lecture_hours", "tutorial_hours", "lab_hours", "is_active"]


class FacultySerializer(TenantSerializer):
    has_account = serializers.SerializerMethodField()

    class Meta:
        model = m.Faculty
        fields = ["id", "employee_code", "full_name", "email", "phone", "department", "designation", "max_periods_per_day",
                  "max_periods_per_week", "max_consecutive", "qualified_courses", "is_active", "has_account"]

    def get_has_account(self, obj):
        return obj.user_id is not None

    def to_representation(self, obj):
        data = super().to_representation(obj)
        request = self.context.get("request")
        if request is not None and getattr(request.user, "role", None) != "ADMIN":
            data.pop("phone", None)  # personal contact numbers are visible to administrators only
        return data


class FacultyAvailabilitySerializer(TenantSerializer):
    class Meta:
        model = m.FacultyAvailability
        fields = ["id", "faculty", "weekday", "start_min", "end_min", "kind", "note"]

    def validate(self, attrs):
        start = attrs.get("start_min", getattr(self.instance, "start_min", None))
        end = attrs.get("end_min", getattr(self.instance, "end_min", None))
        if start is not None and end is not None and start >= end:
            raise serializers.ValidationError({"end_min": "End must be after start."})
        return attrs


class TermSerializer(TenantSerializer):
    class Meta:
        model = m.Term
        fields = ["id", "name", "start_date", "end_date", "is_current"]

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and start >= end:
            raise serializers.ValidationError({"end_date": "End date must be after start date."})
        return attrs


class BreakSerializer(serializers.Serializer):
    after_period = serializers.IntegerField(min_value=1)
    minutes = serializers.IntegerField(min_value=1, max_value=240)
    label = serializers.CharField(max_length=40, required=False, default="Break")


class ShiftSerializer(TenantSerializer):
    breaks = BreakSerializer(many=True, required=False)
    slots = serializers.SerializerMethodField()

    class Meta:
        model = m.Shift
        fields = ["id", "term", "name", "start_time", "period_minutes", "periods_per_day", "working_days", "breaks",
                  "day_periods", "lab_block_periods", "slots"]

    def get_slots(self, obj):
        return timegrid.describe(obj.to_core())

    def validate_working_days(self, value):
        if not value or any(d < 1 or d > 7 for d in value):
            raise serializers.ValidationError("Choose working days between 1 (Mon) and 7 (Sun).")
        return sorted(set(value))

    def validate_day_periods(self, value):
        try:
            return {str(int(k)): int(v) for k, v in (value or {}).items()}
        except (TypeError, ValueError) as exc:
            raise serializers.ValidationError("Use {weekday: periods}.") from exc

    def validate(self, attrs):
        def get(k, default=None):
            return attrs.get(k, getattr(self.instance, k, default))
        if not get("start_time"):
            return attrs
        core = m.core_shift("preview", get("name", ""), get("start_time"), get("period_minutes"), get("periods_per_day"),
                            get("working_days", []), get("breaks", []), get("day_periods", {}))
        errors = timegrid.shift_errors(core)
        if errors:
            raise serializers.ValidationError({"non_field_errors": errors})
        if get("lab_block_periods", 2) > get("periods_per_day"):
            raise serializers.ValidationError({"lab_block_periods": "Lab block cannot exceed periods per day."})
        return attrs


class BatchSerializer(TenantSerializer):
    effective_shift = serializers.SerializerMethodField()

    class Meta:
        model = m.Batch
        fields = ["id", "term", "parent", "program", "department", "name", "code", "semester", "section", "strength",
                  "shift", "home_room", "effective_shift"]

    def get_effective_shift(self, obj):
        sid = obj.effective_shift_id
        return str(sid) if sid else None

    def validate(self, attrs):
        def get(k):
            return attrs.get(k, getattr(self.instance, k, None))
        term, parent, shift = get("term"), get("parent"), get("shift")
        if parent:
            if parent.parent_id:
                raise serializers.ValidationError({"parent": "Sub-batches cannot be nested more than one level."})
            if parent.term_id != term.id:
                raise serializers.ValidationError({"parent": "Parent batch belongs to another term."})
            if get("strength") and get("strength") > parent.strength:
                raise serializers.ValidationError({"strength": "A sub-batch cannot be larger than its batch."})
            if shift and shift.id != parent.shift_id:
                raise serializers.ValidationError({"shift": "Sub-batches always follow their batch's shift."})
            attrs["shift"] = None
        elif not shift:
            raise serializers.ValidationError({"shift": "A batch needs a shift."})
        elif shift.term_id != term.id:
            raise serializers.ValidationError({"shift": "Shift belongs to another term."})
        return attrs


class ElectiveGroupSerializer(TenantSerializer):
    class Meta:
        model = m.ElectiveGroup
        fields = ["id", "term", "name", "batches"]

    def validate(self, attrs):
        term = attrs.get("term", getattr(self.instance, "term", None))
        if any(b.term_id != term.id for b in attrs.get("batches", [])):
            raise serializers.ValidationError({"batches": "All batches must belong to the elective's term."})
        return attrs


class TeachingAssignmentSerializer(TenantSerializer):
    label = serializers.CharField(read_only=True)

    class Meta:
        model = m.TeachingAssignment
        fields = ["id", "term", "course", "kind", "batches", "faculty", "sessions_per_week", "periods_per_session",
                  "room_type", "required_features", "fixed_room", "elective_group", "student_count", "max_per_day",
                  "is_active", "label"]

    def validate(self, attrs):
        def get(k):
            if k in attrs:
                return attrs[k]
            if self.instance is None:
                return None
            v = getattr(self.instance, k)
            return list(v.all()) if k in ("batches", "faculty") else v
        term, batches, eg = get("term"), get("batches") or [], get("elective_group")
        if not batches:
            raise serializers.ValidationError({"batches": "Select at least one batch."})
        if not get("faculty"):
            raise serializers.ValidationError({"faculty": "Select at least one faculty member."})
        if any(b.term_id != term.id for b in batches):
            raise serializers.ValidationError({"batches": "All batches must belong to the assignment's term."})
        if eg and eg.term_id != term.id:
            raise serializers.ValidationError({"elective_group": "Elective group belongs to another term."})
        if get("kind") == m.SessionKind.LAB and "room_type" not in attrs and self.instance is None:
            attrs["room_type"] = m.RoomType.LAB
        return attrs


class CalendarExceptionSerializer(TenantSerializer):
    class Meta:
        model = m.CalendarException
        fields = ["id", "term", "date", "kind", "follows_weekday", "name"]

    def validate(self, attrs):
        def get(k):
            return attrs.get(k, getattr(self.instance, k, None))
        term, date = get("term"), get("date")
        if term and date and not term.start_date <= date <= term.end_date:
            raise serializers.ValidationError({"date": "Date is outside the term."})
        if get("kind") == m.CalendarException.Kind.FOLLOWS_WEEKDAY and not get("follows_weekday"):
            raise serializers.ValidationError({"follows_weekday": "Choose which weekday's timetable to follow."})
        return attrs
