from django.contrib import admin

from .models import GenerationJob, Publication, Timetable, TimetableVersion


@admin.register(Timetable)
class TimetableAdmin(admin.ModelAdmin):
    list_display = ("name", "term", "institution")


@admin.register(TimetableVersion)
class VersionAdmin(admin.ModelAdmin):
    list_display = ("timetable", "number", "status", "source", "created_at")
    list_filter = ("status", "institution")

    def has_change_permission(self, request, obj=None):
        return obj is None or obj.status != TimetableVersion.Status.PUBLISHED


@admin.register(GenerationJob)
class JobAdmin(admin.ModelAdmin):
    list_display = ("term", "status", "created_at", "finished_at")
    list_filter = ("status", "institution")


admin.site.register(Publication)
