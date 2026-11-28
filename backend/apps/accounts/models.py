import hashlib
import secrets
import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.tenancy.models import Institution, TenantModel


class Role(models.TextChoices):
    SUPERUSER = "SUPERUSER", "Superuser"
    ADMIN = "ADMIN", "Admin / Coordinator"
    FACULTY = "FACULTY", "Faculty"
    STUDENT = "STUDENT", "Student"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.update(role=Role.SUPERUSER, is_staff=True, is_superuser=True, institution=None)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT)
    institution = models.ForeignKey(Institution, null=True, blank=True, on_delete=models.CASCADE, related_name="users")
    batch = models.ForeignKey("academics.Batch", null=True, blank=True, on_delete=models.SET_NULL, related_name="students")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    token_version = models.PositiveIntegerField(default=0)
    calendar_token = models.UUIDField(null=True, blank=True, unique=True, editable=False)  # secret ICS feed URL

    objects = UserManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["email"]
        constraints = [models.CheckConstraint(
            name="user_institution_matches_role",
            condition=models.Q(role="SUPERUSER", institution__isnull=True) | (~models.Q(role="SUPERUSER") & models.Q(institution__isnull=False)),
        )]

    def __str__(self):
        return self.email

    def clean(self):
        from django.core.exceptions import ValidationError

        super().clean()
        if self.role == Role.SUPERUSER and self.institution_id:
            raise ValidationError({"institution": "Platform superusers do not belong to an institution."})
        if self.role != Role.SUPERUSER and not self.institution_id:
            raise ValidationError({"institution": "Admins, faculty and students must belong to an institution."})

    def revoke_sessions(self):
        self.token_version += 1
        self.save(update_fields=["token_version"])


def hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


class Invitation(TenantModel):
    code_hash = models.CharField(max_length=64, unique=True, editable=False)
    code_hint = models.CharField(max_length=4, editable=False)
    role = models.CharField(max_length=10, choices=[(r, r) for r in (Role.ADMIN, Role.FACULTY, Role.STUDENT)])
    batch = models.ForeignKey("academics.Batch", null=True, blank=True, on_delete=models.CASCADE)
    faculty = models.ForeignKey("academics.Faculty", null=True, blank=True, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    max_uses = models.PositiveIntegerField(default=1)
    uses = models.PositiveIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    @staticmethod
    def new_code() -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))

    @property
    def is_usable(self) -> bool:
        return self.revoked_at is None and self.uses < self.max_uses and self.expires_at > timezone.now()
