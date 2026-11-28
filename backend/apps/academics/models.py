from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.tenancy.models import TenantModel
from timetable_core import timegrid

WEEKDAY = [MinValueValidator(1), MaxValueValidator(7)]
MINUTE = [MinValueValidator(0), MaxValueValidator(1440)]


class RoomType(models.TextChoices):
    LECTURE = "LECTURE", "Lecture room"
    LAB = "LAB", "Laboratory"
    SEMINAR = "SEMINAR", "Seminar hall"
    TUTORIAL = "TUTORIAL", "Tutorial room"


class SessionKind(models.TextChoices):
    LECTURE = "LECTURE", "Lecture"
    TUTORIAL = "TUTORIAL", "Tutorial"
    LAB = "LAB", "Laboratory"


def _unique(*fields, name):
    return models.UniqueConstraint(fields=["institution", *fields], name=name)


class Department(TenantModel):
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")

    class Meta:
        ordering = ["name"]
        constraints = [_unique("code", name="uniq_department_code")]

    def __str__(self):
        return self.name


class Program(TenantModel):
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="programs")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20)
    duration_semesters = models.PositiveSmallIntegerField(default=8)

    class Meta:
        ordering = ["name"]
        constraints = [_unique("code", name="uniq_program_code")]

    def __str__(self):
        return self.name


class Room(TenantModel):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=30)
    building = models.CharField(max_length=100, blank=True)
    floor = models.CharField(max_length=20, blank=True)
    room_type = models.CharField(max_length=10, choices=RoomType.choices, default=RoomType.LECTURE)
    capacity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    features = ArrayField(models.CharField(max_length=40), default=list, blank=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="rooms")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [_unique("code", name="uniq_room_code")]

    def __str__(self):
        return self.code


class RoomUnavailability(TenantModel):
    """Weekly times a room cannot be used (maintenance, reserved hours). Clock minutes, independent of shifts."""

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="unavailability")
    weekday = models.PositiveSmallIntegerField(validators=WEEKDAY)
    start_min = models.PositiveSmallIntegerField(validators=MINUTE)
    end_min = models.PositiveSmallIntegerField(validators=MINUTE)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["weekday", "start_min"]
        verbose_name_plural = "room unavailability"
        constraints = [models.CheckConstraint(name="room_unavailability_interval",
                                              condition=models.Q(start_min__lt=models.F("end_min")))]


class Course(TenantModel):
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="courses")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    credits = models.DecimalField(max_digits=4, decimal_places=1, default=3)
    lecture_hours = models.PositiveSmallIntegerField(default=3)
    tutorial_hours = models.PositiveSmallIntegerField(default=0)
    lab_hours = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [_unique("code", name="uniq_course_code")]

    def __str__(self):
        return f"{self.code} {self.name}"


class Faculty(TenantModel):
    user = models.OneToOneField("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="faculty_profile")
    employee_code = models.CharField(max_length=30)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="faculty")
    designation = models.CharField(max_length=100, blank=True)
    max_periods_per_day = models.PositiveSmallIntegerField(null=True, blank=True)
    max_periods_per_week = models.PositiveSmallIntegerField(null=True, blank=True)
    max_consecutive = models.PositiveSmallIntegerField(null=True, blank=True)
    qualified_courses = models.ManyToManyField(Course, blank=True, related_name="qualified_faculty")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name_plural = "faculty"
        constraints = [_unique("employee_code", name="uniq_faculty_code")]

    def __str__(self):
        return self.full_name


class AvailabilityKind(models.TextChoices):
    UNAVAILABLE = "UNAVAILABLE", "Unavailable (hard)"
    AVOID = "AVOID", "Prefer not (soft)"
    PREFERRED = "PREFERRED", "Preferred (soft)"


class FacultyAvailability(TenantModel):
    """Stored in clock minutes, not periods: a faculty member may teach in several shifts."""

    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name="availability")
    weekday = models.PositiveSmallIntegerField(validators=WEEKDAY)
    start_min = models.PositiveSmallIntegerField(validators=MINUTE)
    end_min = models.PositiveSmallIntegerField(validators=MINUTE)
    kind = models.CharField(max_length=12, choices=AvailabilityKind.choices, default=AvailabilityKind.UNAVAILABLE)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["weekday", "start_min"]
        constraints = [models.CheckConstraint(name="availability_interval", condition=models.Q(start_min__lt=models.F("end_min")))]


class Term(TenantModel):
    name = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]
        constraints = [models.CheckConstraint(name="term_dates", condition=models.Q(start_date__lt=models.F("end_date")))]

    def __str__(self):
        return self.name


class Shift(TenantModel):
    """Scheduling policy for a group of batches. Period start/end times are computed, never typed in."""

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="shifts")
    name = models.CharField(max_length=60)
    start_time = models.TimeField()
    period_minutes = models.PositiveSmallIntegerField(validators=[MinValueValidator(10), MaxValueValidator(240)])
    periods_per_day = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(16)])
    working_days = ArrayField(models.PositiveSmallIntegerField(validators=WEEKDAY), default=list)
    breaks = models.JSONField(default=list, blank=True)  # [{"after_period": 3, "minutes": 45, "label": "Lunch"}]
    day_periods = models.JSONField(default=dict, blank=True)  # {"6": 4} -> Saturday has 4 periods
    lab_block_periods = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["start_time"]

    def __str__(self):
        return f"{self.name} ({self.term})"

    def to_core(self) -> timegrid.Shift:
        return core_shift(str(self.id), self.name, self.start_time, self.period_minutes, self.periods_per_day,
                          self.working_days, self.breaks, self.day_periods)

    def clean(self):
        errors = timegrid.shift_errors(self.to_core())
        if errors:
            raise ValidationError(errors)


def core_shift(id_, name, start_time, period_minutes, periods_per_day, working_days, breaks, day_periods) -> timegrid.Shift:
    return timegrid.Shift(
        id=id_, name=name, start_min=start_time.hour * 60 + start_time.minute, period_minutes=period_minutes,
        periods_per_day=periods_per_day, working_days=tuple(sorted(set(working_days or ()))),
        breaks=tuple(sorted((timegrid.Break(int(b["after_period"]), int(b["minutes"]), b.get("label") or "Break")
                             for b in (breaks or [])), key=lambda b: b.after_period)),
        day_periods=tuple(sorted((int(k), int(v)) for k, v in (day_periods or {}).items())),
    )


class Batch(TenantModel):
    """A batch/section (parent=None) or a sub-batch such as a lab group (parent=batch)."""

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="batches")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="subgroups")
    program = models.ForeignKey(Program, null=True, blank=True, on_delete=models.SET_NULL, related_name="batches")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="batches")
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=40)
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    section = models.CharField(max_length=10, blank=True)
    strength = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.PROTECT, related_name="batches")
    home_room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.SET_NULL, related_name="home_batches")

    class Meta:
        ordering = ["code"]
        verbose_name_plural = "batches"
        constraints = [models.UniqueConstraint(fields=["term", "code"], name="uniq_batch_code_per_term")]

    def __str__(self):
        return self.name

    @property
    def effective_shift_id(self):
        return self.shift_id or (self.parent.shift_id if self.parent_id else None)


class ElectiveGroup(TenantModel):
    """Options (assignments linked here) run in parallel; students of the batches attend one option each."""

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="elective_groups")
    name = models.CharField(max_length=100)
    batches = models.ManyToManyField(Batch, related_name="elective_groups")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class TeachingAssignment(TenantModel):
    """Who teaches what to whom: `sessions_per_week` sessions of `periods_per_session` consecutive periods."""

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="assignments")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="assignments")
    kind = models.CharField(max_length=10, choices=SessionKind.choices, default=SessionKind.LECTURE)
    batches = models.ManyToManyField(Batch, related_name="assignments")  # >1 = combined class
    faculty = models.ManyToManyField(Faculty, related_name="assignments")  # >1 = team teaching
    sessions_per_week = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(20)])
    periods_per_session = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(8)])
    room_type = models.CharField(max_length=10, choices=RoomType.choices, default=RoomType.LECTURE)
    required_features = ArrayField(models.CharField(max_length=40), default=list, blank=True)
    fixed_room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    elective_group = models.ForeignKey(ElectiveGroup, null=True, blank=True, on_delete=models.SET_NULL, related_name="options")
    student_count = models.PositiveIntegerField(null=True, blank=True)
    max_per_day = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["course__code", "kind"]

    @property
    def label(self) -> str:
        return f"{self.course.code} {self.get_kind_display()}"


class CalendarException(TenantModel):
    class Kind(models.TextChoices):
        HOLIDAY = "HOLIDAY", "Holiday"
        FOLLOWS_WEEKDAY = "FOLLOWS_WEEKDAY", "Follows another weekday's timetable"

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="calendar_exceptions")
    date = models.DateField()
    kind = models.CharField(max_length=16, choices=Kind.choices)
    follows_weekday = models.PositiveSmallIntegerField(null=True, blank=True, validators=WEEKDAY)
    name = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["term", "date"], name="uniq_calendar_day")]
