from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import IntegerRangeField, RangeOperators
from django.db import models
from django.db.models import Deferrable, Func

from apps.academics.models import (
    WEEKDAY,
    Batch,
    Course,
    ElectiveGroup,
    Faculty,
    Room,
    Shift,
    TeachingAssignment,
    Term,
)
from apps.tenancy.models import TenantModel


class IntRange(Func):
    function = "int4range"
    output_field = IntegerRangeField()


def _no_overlap(name, resource):
    """DB-level last line of defence: one resource can never hold overlapping minutes within a version."""
    return ExclusionConstraint(
        name=name,
        expressions=[("version", RangeOperators.EQUAL), (resource, RangeOperators.EQUAL),
                     ("weekday", RangeOperators.EQUAL), (IntRange("start_min", "end_min"), RangeOperators.OVERLAPS)],
        deferrable=Deferrable.DEFERRED,
    )


class Timetable(TenantModel):
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="timetables")
    name = models.CharField(max_length=100, default="Main timetable")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.term})"


class TimetableVersion(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PUBLISHED = "PUBLISHED", "Published"  # immutable: enforced by a database trigger
        ARCHIVED = "ARCHIVED", "Archived"

    class Source(models.TextChoices):
        GENERATED = "GENERATED", "Generated"
        MANUAL = "MANUAL", "Manual edit"
        RESTORED = "RESTORED", "Restored"

    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.GENERATED)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    revision = models.PositiveIntegerField(default=1)  # optimistic locking for editor changesets
    validation = models.JSONField(default=dict, blank=True)
    content_hash = models.CharField(max_length=64, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["timetable", "number"], name="uniq_version_number")]

    def __str__(self):
        return f"{self.timetable} v{self.number}"


class TimetableEntry(TenantModel):
    """A weekly session. Snapshots course, batches, faculty, room and clock times so a version is self-contained."""

    version = models.ForeignKey(TimetableVersion, on_delete=models.CASCADE, related_name="entries")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="entries")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10)
    label = models.CharField(max_length=120)
    elective_group = models.ForeignKey(ElectiveGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.PROTECT, related_name="entries")
    shift = models.ForeignKey(Shift, on_delete=models.PROTECT, related_name="+")
    weekday = models.PositiveSmallIntegerField(validators=WEEKDAY)
    start_min = models.PositiveSmallIntegerField()
    end_min = models.PositiveSmallIntegerField()
    first_period = models.PositiveSmallIntegerField(null=True, blank=True)
    period_count = models.PositiveSmallIntegerField(default=1)
    is_locked = models.BooleanField(default=False)
    batches = models.ManyToManyField(Batch, through="EntryBatch", related_name="+")
    faculty = models.ManyToManyField(Faculty, through="EntryFaculty", related_name="+")

    class Meta:
        ordering = ["weekday", "start_min"]
        indexes = [models.Index(fields=["version", "weekday", "start_min"])]
        constraints = [models.CheckConstraint(name="entry_interval", condition=models.Q(start_min__lt=models.F("end_min"))),
                       _no_overlap("entry_room_no_overlap", "room")]


class EntryFaculty(TenantModel):
    entry = models.ForeignKey(TimetableEntry, on_delete=models.CASCADE, related_name="faculty_links")
    faculty = models.ForeignKey(Faculty, on_delete=models.PROTECT, related_name="+")
    # Denormalised from the entry so the database can forbid double-booking a faculty member.
    version = models.ForeignKey(TimetableVersion, on_delete=models.CASCADE, related_name="+")
    weekday = models.PositiveSmallIntegerField()
    start_min = models.PositiveSmallIntegerField()
    end_min = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "faculty"], name="uniq_entry_faculty"),
                       _no_overlap("entry_faculty_no_overlap", "faculty")]


class EntryBatch(TenantModel):
    entry = models.ForeignKey(TimetableEntry, on_delete=models.CASCADE, related_name="batch_links")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(TimetableVersion, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "batch"], name="uniq_entry_batch")]


class TimetableChange(TenantModel):
    """Audit trail of editor changesets (each one bumps the draft's revision)."""

    version = models.ForeignKey(TimetableVersion, on_delete=models.CASCADE, related_name="changes")
    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    revision = models.PositiveIntegerField()
    ops = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]


class Publication(TenantModel):
    """The version active on date D is the latest publication with effective_from <= D. Versions never change."""

    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name="publications")
    version = models.ForeignKey(TimetableVersion, on_delete=models.PROTECT, related_name="publications")
    effective_from = models.DateField()
    published_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]


class GenerationJob(TenantModel):
    class Status(models.TextChoices):
        QUEUED = "QUEUED"
        RUNNING = "RUNNING"
        SUCCEEDED = "SUCCEEDED"
        PREFLIGHT_FAILED = "PREFLIGHT_FAILED"
        INFEASIBLE = "INFEASIBLE"
        TIMEOUT = "TIMEOUT"
        CANCELLED = "CANCELLED"
        FAILED = "FAILED"

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="generation_jobs")
    timetable = models.ForeignKey(Timetable, null=True, blank=True, on_delete=models.CASCADE, related_name="jobs")
    base_version = models.ForeignKey(TimetableVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    params = models.JSONField(default=dict, blank=True)
    progress = models.JSONField(default=dict, blank=True)
    preflight = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    diagnosis = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)
    result_version = models.ForeignKey(TimetableVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    cancel_requested = models.BooleanField(default=False)
    requested_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_finished(self):
        return self.status not in (self.Status.QUEUED, self.Status.RUNNING)
