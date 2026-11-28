from django.apps import AppConfig


class Config(AppConfig):
    name = "apps.timetables"
    label = "timetables"
    default_auto_field = "django.db.models.BigAutoField"
