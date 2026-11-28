from django.db import models

from apps.tenancy.models import TenantModel


class Notification(TenantModel):
    class Kind(models.TextChoices):
        SUBSTITUTION = "SUBSTITUTION"
        ROOM_CHANGE = "ROOM_CHANGE"
        MOVED = "MOVED"
        CANCELLED = "CANCELLED"
        PUBLISHED = "PUBLISHED"
        LEAVE = "LEAVE"
        GENERAL = "GENERAL"

    recipient = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.GENERAL)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "read_at"])]
