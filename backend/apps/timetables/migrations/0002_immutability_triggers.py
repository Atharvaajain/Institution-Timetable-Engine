"""Published timetable versions are immutable at the database level (bulk updates and raw SQL included).

Purging an institution is still possible inside a transaction that runs: SET LOCAL tt.allow_purge = 'on'.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION tt_guard_version() RETURNS trigger AS $$
BEGIN
  IF current_setting('tt.allow_purge', true) = 'on' THEN RETURN COALESCE(NEW, OLD); END IF;
  IF OLD.status = 'PUBLISHED' THEN
    RAISE EXCEPTION 'Published timetable version % is immutable', OLD.id USING ERRCODE = 'P0001';
  END IF;
  RETURN COALESCE(NEW, OLD);
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION tt_guard_version_child() RETURNS trigger AS $$
DECLARE vids uuid[]; locked int;
BEGIN
  IF current_setting('tt.allow_purge', true) = 'on' THEN RETURN COALESCE(NEW, OLD); END IF;
  IF TG_OP = 'INSERT' THEN vids := ARRAY[NEW.version_id];
  ELSIF TG_OP = 'DELETE' THEN vids := ARRAY[OLD.version_id];
  ELSE vids := ARRAY[OLD.version_id, NEW.version_id]; END IF;
  SELECT count(*) INTO locked FROM timetables_timetableversion WHERE id = ANY(vids) AND status = 'PUBLISHED';
  IF locked > 0 THEN
    RAISE EXCEPTION 'Entries of a published timetable version are immutable' USING ERRCODE = 'P0001';
  END IF;
  RETURN COALESCE(NEW, OLD);
END $$ LANGUAGE plpgsql;

CREATE TRIGGER tt_version_immutable BEFORE UPDATE OR DELETE ON timetables_timetableversion
  FOR EACH ROW EXECUTE FUNCTION tt_guard_version();
CREATE TRIGGER tt_entry_immutable BEFORE INSERT OR UPDATE OR DELETE ON timetables_timetableentry
  FOR EACH ROW EXECUTE FUNCTION tt_guard_version_child();
CREATE TRIGGER tt_entryfaculty_immutable BEFORE INSERT OR UPDATE OR DELETE ON timetables_entryfaculty
  FOR EACH ROW EXECUTE FUNCTION tt_guard_version_child();
CREATE TRIGGER tt_entrybatch_immutable BEFORE INSERT OR UPDATE OR DELETE ON timetables_entrybatch
  FOR EACH ROW EXECUTE FUNCTION tt_guard_version_child();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS tt_version_immutable ON timetables_timetableversion;
DROP TRIGGER IF EXISTS tt_entry_immutable ON timetables_timetableentry;
DROP TRIGGER IF EXISTS tt_entryfaculty_immutable ON timetables_entryfaculty;
DROP TRIGGER IF EXISTS tt_entrybatch_immutable ON timetables_entrybatch;
DROP FUNCTION IF EXISTS tt_guard_version();
DROP FUNCTION IF EXISTS tt_guard_version_child();
"""


class Migration(migrations.Migration):
    dependencies = [("timetables", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
