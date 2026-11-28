from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.academics.models import Faculty, Room
from apps.tenancy.models import TenantModel
from apps.timetables.models import TimetableEntry

MINUTE = [MinValueValidator(0), MaxValueValidator(1440)]


class LeaveRequest(TenantModel):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        APPROVED = "APPROVED"
        REJECTED = "REJECTED"
        CANCELLED = "CANCELLED"

    class Source(models.TextChoices):
        REQUEST = "REQUEST", "Faculty request"
        EMERGENCY = "EMERGENCY", "Emergency absence (recorded by admin)"

    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name="leaves")
    start_date = models.DateField()
    end_date = models.DateField()
    start_min = models.PositiveSmallIntegerField(null=True, blank=True, validators=MINUTE)  # partial-day absence
    end_min = models.PositiveSmallIntegerField(null=True, blank=True, validators=MINUTE)
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.REQUEST)
    requested_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-start_date", "-created_at"]
        constraints = [models.CheckConstraint(name="leave_dates", condition=models.Q(start_date__lte=models.F("end_date")))]


class SessionOverride(TenantModel):
    """A date-specific change to one published class. The published timetable itself is never modified."""

    class Kind(models.TextChoices):
        SUBSTITUTE = "SUBSTITUTE", "Substitute faculty"
        ROOM_CHANGE = "ROOM_CHANGE", "Room change"
        MOVE = "MOVE", "Moved to another time"
        CANCEL = "CANCEL", "Cancelled"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE"
        REVOKED = "REVOKED"

    entry = models.ForeignKey(TimetableEntry, on_delete=models.PROTECT, related_name="overrides")
    date = models.DateField()
    kind = models.CharField(max_length=12, choices=Kind.choices)
    substitute_faculty = models.ForeignKey(Faculty, null=True, blank=True, on_delete=models.PROTECT, related_name="substitutions")
    new_room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    new_date = models.DateField(null=True, blank=True)
    new_start_min = models.PositiveSmallIntegerField(null=True, blank=True, validators=MINUTE)
    new_end_min = models.PositiveSmallIntegerField(null=True, blank=True, validators=MINUTE)
    reason = models.CharField(max_length=300, blank=True)
    leave = models.ForeignKey(LeaveRequest, null=True, blank=True, on_delete=models.SET_NULL, related_name="overrides")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["entry", "date"], condition=models.Q(status="ACTIVE"),
                                               name="one_active_override_per_class_date")]
        indexes = [models.Index(fields=["institution", "date"]), models.Index(fields=["institution", "new_date"])]
