"""Extend the chatbot's SELECT-only, row-level-secured access to room unavailability (free-rooms tool)."""

from importlib import import_module

from django.db import migrations

grants = import_module("apps.ai.migrations.0002_readonly_role_grants")
TABLES = ["academics_roomunavailability"]


class Migration(migrations.Migration):
    dependencies = [("ai", "0002_readonly_role_grants"), ("academics", "0003_room_unavailability")]
    operations = [migrations.RunPython(lambda apps, se: grants.apply(apps, se, TABLES),
                                       lambda apps, se: grants.revert(apps, se, TABLES))]
