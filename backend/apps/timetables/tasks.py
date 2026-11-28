from celery import shared_task

from .services import run_generation


@shared_task(name="timetables.run_generation")
def run_generation_task(job_id: str) -> str:
    return run_generation(job_id).status
