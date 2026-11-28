"""Create/refresh the chatbot's SELECT-only PostgreSQL role and apply its grants + row-level security.

Runs at every container start (idempotent). Needs a database user with CREATEROLE (true for the owner user on Render,
Neon and Supabase). Without it the command warns and the chatbot tools stay disabled; nothing else is affected.
"""

from importlib import import_module

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import DatabaseError, connection, transaction

grants = import_module("apps.ai.migrations.0002_readonly_role_grants")
EXTRA_TABLES = import_module("apps.ai.migrations.0003_readonly_room_unavailability").TABLES


class Command(BaseCommand):
    help = "Create or update the read-only database role used by the AI chatbot tools."

    def _try(self, sql, params=None) -> bool:
        try:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute(sql, params)
            return True
        except DatabaseError as exc:
            self.stderr.write(f"warning: {str(exc).splitlines()[0]}")
            return False

    def handle(self, *args, **options):
        ro = settings.DATABASES["readonly"]
        role, password = ro["USER"], ro["PASSWORD"]
        if not password:
            self.stdout.write("READONLY_DB_PASSWORD is not set: chatbot tools stay disabled (the rest of the app is unaffected).")
            return
        q = connection.ops.quote_name
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            exists = cur.fetchone() is not None
        verb = "ALTER" if exists else "CREATE"
        if not self._try(f"{verb} ROLE {q(role)} WITH LOGIN PASSWORD %s", [password]) and not exists:
            self.stderr.write("warning: could not create the read-only role (the database user needs CREATEROLE); "
                              "chatbot tools stay disabled.")
            return
        self._try(f"ALTER ROLE {q(role)} SET default_transaction_read_only = on")
        self._try(f"ALTER ROLE {q(role)} SET statement_timeout = '5s'")
        self._try(f"GRANT CONNECT ON DATABASE {q(settings.DATABASES['default']['NAME'])} TO {q(role)}")
        with connection.schema_editor() as editor:
            grants.apply(None, editor, grants.TABLES + EXTRA_TABLES)
        self.stdout.write(self.style.SUCCESS(f"Read-only role '{role}' is ready (SELECT only, row-level security)."))
