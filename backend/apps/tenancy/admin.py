from django.contrib import admin

from .models import Institution


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "timezone", "is_active", "created_at")
    search_fields = ("name", "code")
    list_filter = ("is_active",)
