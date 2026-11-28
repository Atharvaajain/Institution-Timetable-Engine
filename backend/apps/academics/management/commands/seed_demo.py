import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.academics.demo import create_demo_institution
from apps.tenancy.models import Institution


class Command(BaseCommand):
    help = "Create a demo institution with realistic data (two shifts, labs, electives)."

    def add_arguments(self, parser):
        parser.add_argument("--code", default="demo")
        parser.add_argument("--batches", type=int, default=4)
        parser.add_argument("--admin-email", default="admin@demo.edu")
        parser.add_argument("--if-missing", action="store_true", help="Do nothing if the institution already exists.")

    def handle(self, *args, **opts):
        if Institution.objects.filter(code=opts["code"]).exists():
            if opts["if_missing"]:
                self.stdout.write(f"Demo institution '{opts['code']}' already exists; nothing to do.")
                return
            raise CommandError(f"Institution '{opts['code']}' already exists.")
        password = os.environ.get("DEMO_ADMIN_PASSWORD") or ("demo-pass-2026" if settings.DEBUG else None)
        if not password:
            raise CommandError("Set DEMO_ADMIN_PASSWORD: the development default is not allowed when DEBUG is off.")
        data = create_demo_institution(code=opts["code"], admin_email=opts["admin_email"], admin_password=password,
                                       n_batches=opts["batches"])
        self.stdout.write(self.style.SUCCESS(
            f"Created {data['institution'].name}. Admin login: {opts['admin_email']} (password from DEMO_ADMIN_PASSWORD "
            "or the development default)."))
