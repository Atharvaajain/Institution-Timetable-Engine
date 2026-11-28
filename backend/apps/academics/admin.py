from django.contrib import admin

from . import models as m

for model, cols in [
    (m.Department, ("name", "code", "institution")), (m.Program, ("name", "code", "institution")),
    (m.Room, ("code", "name", "room_type", "capacity", "institution")),
    (m.RoomUnavailability, ("room", "weekday", "start_min", "end_min", "institution")), (m.Course, ("code", "name", "institution")),
    (m.Faculty, ("full_name", "employee_code", "institution")), (m.Term, ("name", "start_date", "end_date", "institution")),
    (m.Shift, ("name", "term", "start_time", "periods_per_day")), (m.Batch, ("code", "name", "term", "strength")),
    (m.ElectiveGroup, ("name", "term")), (m.TeachingAssignment, ("course", "kind", "term", "sessions_per_week")),
]:
    admin.site.register(model, type(f"{model.__name__}Admin", (admin.ModelAdmin,),
                                    {"list_display": cols, "list_filter": ("institution",)}))
