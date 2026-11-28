"""Run at startup: jobs interrupted by a restart are marked failed; queued jobs are queued again."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.timetables.models import GenerationJob
from apps.timetables.tasks import run_generation_task


class Command(BaseCommand):
    help = "Recover timetable generation jobs after a restart."

    def handle(self, *args, **options):
        interrupted = GenerationJob.objects.filter(status=GenerationJob.Status.RUNNING).update(
            status=GenerationJob.Status.FAILED, finished_at=timezone.now(),
            error="Interrupted by a server restart. Start the generation again.")
        queued = list(GenerationJob.objects.filter(status=GenerationJob.Status.QUEUED).values_list("id", flat=True))
        requeued = 0
        for job_id in queued:
            try:
                run_generation_task.delay(str(job_id))
                requeued += 1
            except Exception as exc:  # noqa: BLE001 - broker down: leave queued, report it
                self.stderr.write(f"warning: could not re-queue job {job_id}: {exc}")
                break
        self.stdout.write(f"Generation jobs: {interrupted} interrupted job(s) marked failed, {requeued} re-queued.")
