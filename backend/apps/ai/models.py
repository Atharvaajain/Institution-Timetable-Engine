from django.db import models

from apps.tenancy.models import TenantModel


class SetupDraft(TenantModel):
    """AI (or pasted) proposal of institution data. Nothing is written until an admin explicitly confirms."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT"
        APPLIED = "APPLIED"
        DISCARDED = "DISCARDED"

    term = models.ForeignKey("academics.Term", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    prompt = models.TextField(blank=True)
    provider = models.CharField(max_length=30, blank=True)
    proposal = models.JSONField(default=dict)
    validation = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    applied_summary = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    applied_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ChatLog(TenantModel):
    """Audit trail of chatbot questions and the read-only tools it called."""

    user = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    question = models.TextField()
    answer = models.TextField(blank=True)
    tool_calls = models.JSONField(default=list, blank=True)
    provider = models.CharField(max_length=30, blank=True)
