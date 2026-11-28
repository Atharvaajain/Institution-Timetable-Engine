"""SELECT-only access + row-level security for the chatbot's database role.

The role itself (default tt_readonly) is created outside Django because creating roles needs superuser rights.
If it does not exist this migration is a no-op (the chatbot then cannot connect, and AI tools fail closed).
Rows are visible to the role only when `app.institution_id` matches the row's institution.
"""

from django.conf import settings
from django.db import migrations

TABLES = [
    "academics_department", "academics_program", "academics_room", "academics_course", "academics_faculty",
    "academics_facultyavailability", "academics_term", "academics_shift", "academics_batch", "academics_electivegroup",
    "academics_teachingassignment", "academics_calendarexception", "timetables_timetable", "timetables_timetableversion",
    "timetables_timetableentry", "timetables_entryfaculty", "timetables_entrybatch", "timetables_publication",
    "substitutions_leaverequest", "substitutions_sessionoverride",
]


def apply(apps, schema_editor, tables=None):
    tables = TABLES if tables is None else tables
    role = settings.DATABASES["readonly"]["USER"]
    with schema_editor.connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
        if not cur.fetchone():
            return
        q = schema_editor.quote_name
        cur.execute(f"GRANT USAGE ON SCHEMA public TO {q(role)}")
        for table in tables:
            cur.execute(f"GRANT SELECT ON {q(table)} TO {q(role)}")
            cur.execute(f"ALTER TABLE {q(table)} ENABLE ROW LEVEL SECURITY")
            cur.execute(f"DROP POLICY IF EXISTS tenant_readonly ON {q(table)}")
            cur.execute(f"CREATE POLICY tenant_readonly ON {q(table)} FOR SELECT TO {q(role)} "
                        "USING (institution_id::text = current_setting('app.institution_id', true))")


def revert(apps, schema_editor, tables=None):
    tables = TABLES if tables is None else tables
    role = settings.DATABASES["readonly"]["USER"]
    with schema_editor.connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
        exists = bool(cur.fetchone())
        q = schema_editor.quote_name
        for table in tables:
            cur.execute(f"DROP POLICY IF EXISTS tenant_readonly ON {q(table)}")
            cur.execute(f"ALTER TABLE {q(table)} DISABLE ROW LEVEL SECURITY")
            if exists:
                cur.execute(f"REVOKE SELECT ON {q(table)} FROM {q(role)}")


class Migration(migrations.Migration):
    dependencies = [("ai", "0001_initial"), ("academics", "0001_initial"), ("timetables", "0003_timetable_change"),
                    ("substitutions", "0001_initial")]
    operations = [migrations.RunPython(apply, revert)]
